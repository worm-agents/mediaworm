"""The worm's pass: a Windows scheduled task (install_task.ps1) runs `pythonw automation.py` every
`worm.pass_every_minutes`. Unless the worm is paused, each pass does the first thing that's due:

1. publish the oldest ready post, if a publishing time has come (with GRACE and retries);
2. otherwise, if fewer posts are ready than the buffer (colchón), make one: topic, pictures, text, slides;
3. otherwise, sync the Pinterest boards not synced today;
4. otherwise, hunt for trends on TikTok and learn a formato, if one is due (tendencias.due);
5. otherwise, read the metrics if they are stale.

What it does goes to the worm's state and activity log (worm.py). A failure doesn't stop the worm: a failed
creation waits CREATE_RETRY and the pass goes on with the next step. Passes never overlap (pass_lock).
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta

import jobs
import lifecycle
import photos
import pinterest
import settings
import formatos
import store
import tendencias
import tiktok
import worm

STATE = store.DATA / "automatizacion.json"
TASK_NAME = "MediaWorm - Automatizacion"
# If the computer was off at a publishing time, the post still goes out up to this late; later, the slot is skipped.
GRACE = timedelta(hours=2)
# A publishing time whose post failed (Chrome closed, usage limit…) is tried again this often, within GRACE.
RETRY_EVERY = timedelta(minutes=20)
MAX_SLOT_ATTEMPTS = 4
# After a creation fails (no pictures, Claude's limit...), the next try waits this long.
CREATE_RETRY = timedelta(minutes=30)
LOCK = store.DATA / "pasada.lock"
# A lock older than this belongs to a pass that hung (the task stops a run after 50 minutes).
LOCK_STALE = timedelta(hours=1)
DAYS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


# ---------- state ----------

def load_state() -> dict:
    """Which publishing times were served and which are being retried. What happened goes to the worm's log."""
    if not STATE.exists():
        return {"done_slots": {}, "retries": {}}
    state = json.loads(STATE.read_text(encoding="utf-8"))
    state.pop("events", None)  # older files kept the activity here; it lives in worm.py now
    state.setdefault("done_slots", {})
    state.setdefault("retries", {})
    return state


def save_state(state: dict) -> None:
    cutoff = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
    state["done_slots"] = {k: v for k, v in state["done_slots"].items() if k >= cutoff}
    state["retries"] = {k: v for k, v in state.get("retries", {}).items() if k >= cutoff}
    store.write_json(STATE, state)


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


def next_step(now: datetime | None = None) -> dict | None:
    """The next publishing time and the post that goes out then: {"at", "post_id", "topic"}; post_id is None
    when the queue is empty. None when the worm is paused or has no publishing times."""
    config = store.load_config()
    auto = config["worm"]
    if auto["paused"] or not auto["times"]:
        return None
    slots = upcoming_slots(now or datetime.now(), auto, 1, load_state()["done_slots"])
    if not slots:
        return None
    ready = lifecycle.queue(store.list_posts())
    post = ready[0] if ready else None
    return {"at": slots[0].isoformat(timespec="minutes"), "post_id": post and post["id"], "topic": post and post["topic"]}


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


def sound_for(post: dict, config: dict, posts: list[dict]) -> dict | None:
    """The TikTok sound a post goes out with: none for a video (its sound is inside); the one you chose for it; for
    a carousel of a learned
    formato, the sound of the original video if it has a name of its own; otherwise the next one of the rotation."""
    if store.post_format(post) == "video":
        return None
    if post.get("tiktok_sound"):  # the one you chose in Ver / editar
        return post["tiktok_sound"]
    formato = formatos.get(formatos.of_post(post)) or {}
    track = formato.get("track") or {}
    name = (track.get("name") or "").strip()
    if name and not re.match(r"(?i)(sonido original|original sound|son original|som original)", name):
        return {"name": name, "artist": track.get("artist") or ""}
    return next_sound(config, posts)


# ---------- the pass ----------

@contextmanager
def pass_lock():
    """Yields True if this pass got the lock, False if another one is running. A lock left by a pass that died
    (its process is gone, or it's older than LOCK_STALE) is taken over."""
    store.DATA.mkdir(parents=True, exist_ok=True)
    try:
        held = json.loads(LOCK.read_text(encoding="utf-8"))
        since = datetime.fromisoformat(held["at"]).replace(tzinfo=None)
        if not jobs.process_alive(held["pid"]) or since < datetime.now() - LOCK_STALE:
            LOCK.unlink(missing_ok=True)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError):
        LOCK.unlink(missing_ok=True)  # unreadable: left half-written by a pass that died
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        yield False
        return
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"pid": os.getpid(), "at": store.now()}, handle)
    try:
        yield True
    finally:
        LOCK.unlink(missing_ok=True)


def tick(now: datetime | None = None, studio: tiktok.Studio = tiktok.CHROME,
         finder: pinterest.Finder = pinterest.CHROME, scout: tendencias.Scout = tendencias.SCOUT) -> str:
    """One pass of the worm (see the module docstring). Returns what it did, for the log."""
    with pass_lock() as mine:
        if not mine:
            return "hay otra pasada en curso"
        return _pass(now or datetime.now(), studio, finder, scout)


def _pass(now: datetime, studio: tiktok.Studio, finder: pinterest.Finder, scout: tendencias.Scout) -> str:
    config = store.load_config()
    if config["worm"]["paused"]:
        if worm.current()["state"] in ("durmiendo", "con_problema"):
            worm.set_state("pausado")
        return "gusano en pausa"
    released = jobs.release_stuck_publishing()
    posts = store.list_posts()
    if lifecycle.publishing(posts):
        return "hay una publicación en curso"
    state = load_state()
    state["last_tick"] = store.now()
    save_state(state)
    for post in released:
        worm.log(f"«{post['topic']}» quedó a medio publicar porque el proceso se cortó: lo dejé para revisar",
                 kind="error", post_id=post["id"])

    did = _publish_step(now, config, posts, studio)
    if did is None:
        did = _create_step(now, config, posts, finder)
    if did is None:
        did = _sync_step(now, config, finder)
    if did is None:
        did = _hunt_step(now, config, scout)
    if did is None:
        did = _metrics_step(now, config, studio)
    if not any(jobs.running(kind) for kind in jobs.FILES):  # a job in its own process says what the worm does
        worm.rest()
    return did or "nada para hacer"


def _publish_step(now: datetime, config: dict, posts: list[dict], studio: tiktok.Studio) -> str | None:
    """Publishes the oldest ready post if a publishing time has come. While a failed time waits for its retry,
    nothing else runs: publishing comes first."""
    state = load_state()
    slot = due_slot(now, config["worm"], state["done_slots"])
    if slot is None:
        return None
    key = slot_key(slot)
    retry = state["retries"].get(key, {})
    if retry and now < datetime.fromisoformat(retry["next"]):
        return f"reintento a las {retry['next'][11:16]}"
    ready = lifecycle.queue(posts)
    if not ready:
        state["done_slots"][key] = None
        worm.log(f"Llegó el horario de las {slot:%H:%M} y no tenía ningún video listo", kind="error")
        save_state(state)
        return "cola vacía"
    post = ready[0]
    # Mark the slot first: if the run is cut halfway, the next one won't publish twice.
    state["done_slots"][key] = post["id"]
    save_state(state)
    lifecycle.start_publishing(post["id"], sound=sound_for(post, config, posts),
                               reason=f"Publicación automática del horario {key}")
    result = jobs.run("publish", post["id"], studio=studio)
    state = load_state()
    if result["status"] != "publicado":
        attempts = state["retries"].get(key, {}).get("count", 0) + 1
        retry_at = now + RETRY_EVERY
        if attempts < MAX_SLOT_ATTEMPTS and retry_at <= slot + GRACE:
            # Free the slot so a later run tries again (the same post, since it went back to the queue).
            state["done_slots"].pop(key, None)
            state["retries"][key] = {"count": attempts, "next": retry_at.isoformat(timespec="seconds")}
            worm.log(f"Vuelvo a intentar con «{post['topic']}» a las {retry_at:%H:%M}", post_id=post["id"])
        else:
            worm.log(f"No intento más publicar en el horario de las {slot:%H:%M}", kind="error", post_id=post["id"])
    save_state(state)
    return result["status"]


def _create_step(now: datetime, config: dict, posts: list[dict], finder: pinterest.Finder) -> str | None:
    """Makes one post if the queue has fewer ready posts than the buffer. After a failure, waits CREATE_RETRY."""
    if len(lifecycle.queue(posts)) >= config["worm"]["buffer"] or jobs.running("create"):
        return None
    wait = load_state().get("create_retry_at")
    if wait and now < datetime.fromisoformat(wait):
        return None
    try:
        jobs.run("create", finder=finder)
    except Exception:  # noqa: BLE001 - the job already told the worm what went wrong
        state = load_state()
        state["create_retry_at"] = (now + CREATE_RETRY).isoformat(timespec="seconds")
        save_state(state)
        return None  # go on with what can still be done
    state = load_state()
    state.pop("create_retry_at", None)
    save_state(state)
    return "creado"


def _sync_step(now: datetime, config: dict, finder: pinterest.Finder) -> str | None:
    if not photos.boards_due(config, now):
        return None
    worm.set_state("buscando")
    photos.sync_boards(config, finder, now)
    return "tableros"


def _hunt_step(now: datetime, config: dict, scout: tendencias.Scout) -> str | None:
    if jobs.running("hunt") or not tendencias.due(config, now):
        return None
    try:
        jobs.run("hunt", scout=scout)
    except Exception:  # noqa: BLE001 - the job already told the worm; tendencias waits RETRY_EVERY
        pass
    return "tendencias"


def _metrics_step(now: datetime, config: dict, studio: tiktok.Studio) -> str | None:
    hours = config["worm"]["metrics_every_hours"]
    if hours <= 0:
        return None
    job = jobs.status("metrics")
    last = job.get("finished") or job.get("started")
    stale = not last or datetime.fromisoformat(last).replace(tzinfo=None) < now - timedelta(hours=hours)
    if job["state"] == "running" or not stale:
        return None
    try:
        jobs.run("metrics", studio=studio)
    except Exception:  # noqa: BLE001 - the job already told the worm
        pass
    return "métricas"


# ---------- the Windows task ----------

def task_installed() -> bool:
    done = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode == 0


def install_task() -> str:
    """Creates (or recreates) the task with the configured pass frequency: call it again when that changes."""
    script = store.ROOT / "install_task.ps1"
    minutes = store.load_config()["worm"]["pass_every_minutes"]
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                           "-Minutes", str(minutes)],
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
