"""Background jobs: creating videos, reading metrics, publishing and rehearsing, each in its own process.

The dashboard starts a job with start(kind, *args) and follows it with status(kind); the job itself (the child
process, or automation.py running it inline) goes through run(kind, *args). Each kind keeps one state file in
data/ that only this module writes:

    {"state": "running" | "done" | "error", "started", "finished", "pid", "heartbeat", "message", ...progress}

status() returns {"state": "idle"} when the kind never ran. One rule decides when a job died: a running job
whose process is gone, that never started, or that hasn't reported for too long is treated as an error.

    python jobs.py publish|rehearse <post id>
    python jobs.py create [cantidad]
    python jobs.py metrics
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import lifecycle
import publisher
import store
import tiktok

# The state file of each kind, in data/.
FILES = {
    "create": "creando.json",
    "metrics": "metricas_estado.json",
    "publish": "publicando.json",
    "rehearse": "ensayando.json",
}
LOG = "publicador.log"
# A job that was launched but never reported its process within this time didn't start.
STARTUP_GRACE = timedelta(minutes=2)
# While a job works, a background thread in its process reports every HEARTBEAT_EVERY. A job silent for longer
# than MAX_SILENCE is frozen, even if its process still exists.
HEARTBEAT_EVERY = timedelta(minutes=1)
MAX_SILENCE = timedelta(minutes=20)
STALE_MESSAGE = "El proceso se cortó antes de terminar."


class JobBusy(RuntimeError):
    """That kind of job is already running."""


def path(kind: str) -> Path:
    if kind not in FILES:
        raise ValueError(f"Trabajo desconocido: {kind}")
    return store.DATA / FILES[kind]


# ---------- reading the state ----------

def _when(text: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(text).astimezone() if text else None
    except ValueError:
        return None


def _alive(pid: int) -> bool:
    """Whether a process with this id is running. On Windows os.kill(pid, 0) would kill it, so ask the system."""
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() == 5  # access denied: it exists, it's just not ours
        try:
            code = ctypes.c_ulong()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def is_stale(job: dict, now: datetime | None = None) -> bool:
    """A running job died: its process is gone, it never started, or it stopped reporting."""
    now = now or datetime.now().astimezone()
    beat = _when(job.get("heartbeat") or job.get("started"))
    if beat is None:
        return True
    silent = now - beat
    if job.get("pid"):
        if not _alive(job["pid"]):
            return True
    elif silent > STARTUP_GRACE:
        return True
    return silent > MAX_SILENCE


def status(kind: str, now: datetime | None = None) -> dict:
    """The last run of this kind of job: state running, done or error (or idle if it never ran), with its
    progress fields. A running job that died shows up as an error with stale=True."""
    file = path(kind)
    if not file.exists():
        return {"state": "idle"}
    try:
        job = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"state": "idle"}
    if job.get("state") == "running" and is_stale(job, now):
        return {**job, "state": "error", "stale": True, "message": STALE_MESSAGE}
    return job


def running(kind: str, now: datetime | None = None) -> bool:
    return status(kind, now)["state"] == "running"


# ---------- what each kind does ----------

def _create(args: list[str], studio: tiktok.Studio, progress: Callable[..., None]) -> dict:
    """Runs create.create_auto `count` times in a row (each one sees the topics of the previous ones).
    A failed video doesn't stop the rest; the job fails only if none was made."""
    import create
    count = _count(args)
    topics: list[str] = []
    errors: list[str] = []
    last = None
    for _ in range(count):
        try:
            last = create.create_auto()
            topics.append(last["topic"])
        except Exception as exc:  # noqa: BLE001 - the dashboard shows whatever went wrong
            errors.append(str(exc)[:400])
        progress(done=len(topics), failed=len(errors), topics=topics, errors=errors)
    if not topics:
        raise RuntimeError(" | ".join(errors)[:400])
    return last


def _count(args: list[str]) -> int:
    return max(1, int(args[0])) if args else 1


def _initial(kind: str, args: list[str]) -> dict:
    """Progress fields a job shows from the moment it's launched."""
    if kind == "create":
        return {"total": _count(args), "done": 0, "failed": 0, "topics": []}
    if kind in ("publish", "rehearse"):
        return {"post_id": args[0]}
    return {}


def _work(kind: str, args: list[str], studio: tiktok.Studio, progress: Callable[..., None]):
    if kind == "create":
        return _create(args, studio, progress)
    if kind == "metrics":
        return publisher.refresh_metrics(studio)
    if kind == "publish":
        return publisher.publish(args[0], studio)
    if kind == "rehearse":
        return publisher.rehearse(args[0], studio)
    raise ValueError(f"Trabajo desconocido: {kind}")


def _summary(kind: str, result: dict) -> dict:
    """What the finished job leaves in its state file."""
    if kind == "create":
        return {"post_id": result["id"], "topic": result["topic"]}
    if kind == "metrics":
        return {"read": result["read"], "matched": result["matched"], "message": result.get("message", "")}
    if kind == "publish":
        return {"status": result["status"], "message": result.get("last_error") or ""}
    return {"message": result.get("message", "")} if result else {}


# ---------- running ----------

def run(kind: str, *args: str, studio: tiktok.Studio = tiktok.CHROME):
    """Does the job in this process, keeping its state file up to date. Returns what the job returns (the post,
    the metrics summary…) and re-raises its error after recording it."""
    file = path(kind)
    job = {"state": "running", "started": store.now(), "heartbeat": store.now(), "pid": os.getpid(),
           "args": list(args), **_initial(kind, list(args))}
    store.write_json(file, job)
    lock = threading.Lock()
    finished = threading.Event()

    def progress(**fields) -> None:
        with lock:
            if not finished.is_set():
                job.update(fields, heartbeat=store.now())
                store.write_json(file, job)

    def beat() -> None:
        # A Claude in Chrome run reports nothing for up to 15 minutes: keep saying the process is alive.
        while not finished.wait(HEARTBEAT_EVERY.total_seconds()):
            progress()

    threading.Thread(target=beat, daemon=True).start()

    def finish(state: dict) -> None:
        with lock:
            finished.set()
            store.write_json(file, state)

    try:
        result = _work(kind, list(args), studio, progress)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - recorded for the dashboard, then raised
        finish({**job, "state": "error", "finished": store.now(), "message": str(exc)[:400]})
        raise
    # A batch of videos that partly failed says so in its message.
    finish({**job, "state": "done", "finished": store.now(),
            "message": " | ".join(job.get("errors") or [])[:400], **_summary(kind, result)})
    return result


def start(kind: str, *args: str) -> None:
    """Launches `python jobs.py <kind> <args>` detached from the dashboard, logging to data/publicador.log.
    The job shows as running right away; if its process never comes up, status() turns it into an error."""
    if running(kind):
        raise JobBusy(f"Ya hay un trabajo «{kind}» en curso")
    file = path(kind)
    store.write_json(file, {"state": "running", "started": store.now(), "heartbeat": store.now(), "pid": None,
                            "args": list(args), **_initial(kind, list(args))})
    store.DATA.mkdir(exist_ok=True)
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        with open(store.DATA / LOG, "a", encoding="utf-8") as log:
            subprocess.Popen([str(pythonw if pythonw.exists() else python), str(store.ROOT / "jobs.py"), kind, *args],
                             cwd=store.ROOT, stdout=log, stderr=subprocess.STDOUT, creationflags=flags, env=env)
    except OSError as exc:
        store.write_json(file, {"state": "error", "started": store.now(), "finished": store.now(),
                                "args": list(args), "message": f"No se pudo lanzar el proceso: {exc}"})
        raise


# ---------- posts left behind ----------

def release_stuck_publishing(now: datetime | None = None) -> list[dict]:
    """Posts left «Publicando…» by a publish job that died go out of the queue as errors, to be checked by hand
    (it may have gone out). A post that just started publishing is left alone while its job comes up."""
    now = now or datetime.now().astimezone()
    if running("publish", now):
        return []
    released = []
    for post in lifecycle.publishing(store.list_posts()):
        since = _when((post.get("log") or [{}])[-1].get("at"))
        if since is not None and now - since < STARTUP_GRACE:
            continue
        released.append(lifecycle.mark_error(
            post["id"], "El proceso que publicaba se cortó: revisá en TikTok Studio si salió antes de volver a la cola"))
    return released


def main(argv: list[str]) -> None:
    kinds = {"publish": 1, "rehearse": 1, "metrics": 0}
    if argv and argv[0] in kinds and len(argv) == kinds[argv[0]] + 1:
        result = run(argv[0], *argv[1:])
    elif argv and argv[0] == "create" and len(argv) in (1, 2):
        result = run("create", *argv[1:])
    else:
        raise SystemExit("Uso: python jobs.py publish <id> | rehearse <id> | create [cantidad] | metrics")
    print(json.dumps(_summary(argv[0], result), ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
