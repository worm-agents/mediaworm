"""Automatic publishing: a queue of ready posts goes out at set times, rotating TikTok sounds.

A Windows scheduled task (install_task.ps1) runs `pythonw automation.py` every 10 minutes. Each run
publishes at most one post (the oldest ready one) if a publishing time has come, or refreshes the
metrics when they are stale. Nothing happens unless automation is turned on in Publicaciones.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
from datetime import datetime, timedelta

import jobs
import lifecycle
import settings
import store
import tiktok

STATE = store.DATA / "automatizacion.json"
TASK_NAME = "MediaWorm - Automatizacion"
# If the computer was off at a publishing time, the post still goes out up to this late; later, the slot is skipped.
GRACE = timedelta(hours=2)
# A publishing time whose post failed (Chrome closed, usage limit…) is tried again this often, within GRACE.
RETRY_EVERY = timedelta(minutes=20)
MAX_SLOT_ATTEMPTS = 4
DAYS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


# ---------- state ----------

def load_state() -> dict:
    if not STATE.exists():
        return {"done_slots": {}, "events": [], "retries": {}}
    state = json.loads(STATE.read_text(encoding="utf-8"))
    state.setdefault("done_slots", {})
    state.setdefault("events", [])
    state.setdefault("retries", {})
    return state


def save_state(state: dict) -> None:
    cutoff = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
    state["done_slots"] = {k: v for k, v in state["done_slots"].items() if k >= cutoff}
    state["retries"] = {k: v for k, v in state.get("retries", {}).items() if k >= cutoff}
    state["events"] = state["events"][-50:]
    store.write_json(STATE, state)


def event(state: dict, message: str) -> None:
    state["events"].append({"at": store.now(), "message": message})


# ---------- schedule ----------

def _slot(day: datetime, hhmm: str) -> datetime:
    hour, minute = (int(x) for x in hhmm.split(":"))
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def slot_key(slot: datetime) -> str:
    return slot.strftime("%Y-%m-%d %H:%M")


def due_slot(now: datetime, auto: dict, done: dict) -> datetime | None:
    """The publishing time that should be served now, if any (the most recent one, not yet done, within GRACE)."""
    candidates = []
    for back in (0, 1):  # yesterday too, for a time just before midnight
        day = now - timedelta(days=back)
        if day.weekday() not in auto.get("days", range(7)):
            continue
        for hhmm in auto.get("times", []):
            slot = _slot(day, hhmm)
            if slot <= now <= slot + GRACE and slot_key(slot) not in done:
                candidates.append(slot)
    return max(candidates) if candidates else None


def upcoming_slots(now: datetime, auto: dict, count: int, done: dict | None = None) -> list[datetime]:
    """The next `count` publishing times, starting with any still-due one."""
    done = done or {}
    slots: list[datetime] = []
    for ahead in range(15):
        day = now + timedelta(days=ahead)
        if day.weekday() not in auto.get("days", range(7)):
            continue
        for hhmm in sorted(auto.get("times", [])):
            slot = _slot(day, hhmm)
            if slot_key(slot) in done or slot + GRACE < now:
                continue
            slots.append(slot)
            if len(slots) == count:
                return slots
    return slots


# ---------- sounds ----------

def last_used(posts: list[dict]) -> dict[str, str]:
    """Sound name → when it was last published."""
    used: dict[str, str] = {}
    for post in posts:
        name, when = post.get("sound"), post.get("published_at")
        if name and when and when > used.get(name, ""):
            used[name] = when
    return used


def next_sound(config: dict, posts: list[dict], rng: random.Random | None = None) -> dict | None:
    """The sound for the next post according to the rotation mode."""
    options = settings.active_sounds(config)
    if not options:
        return None
    mode = config["music"]["rotation"]
    if mode == "fixed" or len(options) == 1:
        return options[0]
    used = last_used(posts)
    if mode == "random":
        latest = max(used, key=used.get) if used else None
        pool = [s for s in options if s["name"] != latest] or options
        return (rng or random).choice(pool)
    # "order": the one unused for the longest (never used first, in list order).
    return min(options, key=lambda s: used.get(s["name"], ""))


# ---------- the scheduled run ----------

def tick(now: datetime | None = None, studio: tiktok.Studio = tiktok.CHROME) -> str:
    """One scheduled run: publishes the next post if a time has come, or refreshes stale metrics."""
    config = store.load_config()
    auto = config["automation"]
    if not auto.get("enabled"):
        return "automatización apagada"
    released = jobs.release_stuck_publishing()
    posts = store.list_posts()
    if lifecycle.publishing(posts):
        return "hay una publicación en curso"
    now = now or datetime.now()
    state = load_state()
    state["last_tick"] = store.now()
    for post in released:
        event(state, f"«{post['topic']}» quedó en «Publicando…» porque el proceso se cortó: pasó a Para revisar")

    slot = due_slot(now, auto, state["done_slots"])
    retry = state["retries"].get(slot_key(slot), {}) if slot is not None else {}
    if retry and now < datetime.fromisoformat(retry["next"]):
        save_state(state)
        return f"reintento a las {retry['next'][11:16]}"
    if slot is not None:
        ready = lifecycle.queue(posts)
        if not ready:
            state["done_slots"][slot_key(slot)] = None
            event(state, f"{slot_key(slot)}: no había publicaciones listas en la cola")
            save_state(state)
            return "cola vacía"
        post = ready[0]
        sound = next_sound(config, posts)
        # Mark the slot first: if the run is cut halfway, the next one won't publish twice.
        state["done_slots"][slot_key(slot)] = post["id"]
        save_state(state)
        lifecycle.start_publishing(post["id"], sound=sound, reason=f"Publicación automática del horario {slot_key(slot)}")
        result = jobs.run("publish", post["id"], studio=studio)
        state = load_state()
        key = slot_key(slot)
        message = f"{key}: «{post['topic']}» → {lifecycle.label(result)}"
        if result["status"] != "publicado":
            attempts = state["retries"].get(key, {}).get("count", 0) + 1
            retry_at = now + RETRY_EVERY
            reason = result.get("last_error") or "falló"
            if attempts < MAX_SLOT_ATTEMPTS and retry_at <= slot + GRACE:
                # Free the slot so a later run tries again (the same post, since it went back to the queue).
                state["done_slots"].pop(key, None)
                state["retries"][key] = {"count": attempts, "next": retry_at.isoformat(timespec="seconds")}
                message += f": {reason} Reintento a las {retry_at:%H:%M}."
            else:
                message += f": {reason} No se reintenta más en este horario."
        event(state, message)
        save_state(state)
        return result["status"]

    hours = float(auto.get("metrics_every_hours") or 0)
    if hours > 0:
        job = jobs.status("metrics")
        last = job.get("finished") or job.get("started")
        stale = not last or datetime.fromisoformat(last).replace(tzinfo=None) < now - timedelta(hours=hours)
        if job["state"] != "running" and stale:
            try:
                jobs.run("metrics", studio=studio)
                event(state, "Métricas actualizadas")
            except Exception as exc:  # noqa: BLE001
                event(state, f"No se pudieron leer las métricas: {exc}")
            save_state(state)
            return "métricas"
    save_state(state)
    return "nada para hacer"


# ---------- the Windows task ----------

def task_installed() -> bool:
    done = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode == 0


def install_task() -> str:
    script = store.ROOT / "install_task.ps1"
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                          capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout).strip()[:400])
    return done.stdout.strip()


def uninstall_task() -> None:
    subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


if __name__ == "__main__":
    # Run windowless by the scheduled task: everything goes to data/automatizacion.log.
    store.DATA.mkdir(exist_ok=True)
    with open(store.DATA / "automatizacion.log", "a", encoding="utf-8") as log:
        sys.stdout = sys.stderr = log
        try:
            print(datetime.now().isoformat(timespec="seconds"), tick(), flush=True)
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
