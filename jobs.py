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
    python jobs.py hunt          look for trends on TikTok and learn a formato (tendencias.py)
    python jobs.py rebrand <id>  redo a learned formato with the Marca and re-render its posts in the queue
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
import pinterest
import publisher
import store
import tiktok
import worm

# The state file of each kind, in data/.
FILES = {
    "create": "creando.json",
    "metrics": "metricas_estado.json",
    "publish": "publicando.json",
    "rehearse": "ensayando.json",
    "hunt": "investigando.json",
    "rebrand": "rediseñando.json",
}
LOG = "publicador.log"
# A job that was launched but never reported its process within this time didn't start.
STARTUP_GRACE = timedelta(minutes=2)
# While a job works, a background thread in its process reports every HEARTBEAT_EVERY. A job silent for longer
# than MAX_SILENCE is frozen, even if its process still exists.
HEARTBEAT_EVERY = timedelta(minutes=1)
MAX_SILENCE = timedelta(minutes=20)
STALE_MESSAGE = "El proceso se cortó antes de terminar."
# What the worm is doing while each kind runs, and what that work needs (see worm.NEEDS).
WORM_STATE = {"create": "creando", "metrics": "midiendo", "publish": "publicando", "rehearse": "publicando",
              "hunt": "investigando", "rebrand": "diseñando"}
FAILED = {"create": "No pude armar un video", "metrics": "No pude leer las métricas", "publish": "No pude publicar",
          "rehearse": "No pude ensayar la subida", "hunt": "No pude mirar las tendencias de TikTok",
          "rebrand": "No pude aplicar la marca al formato"}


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


def process_alive(pid: int) -> bool:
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
        if not process_alive(job["pid"]):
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

def _create(args: list[str], finder: pinterest.Finder, progress: Callable[..., None]) -> dict:
    """Runs create.create_auto `count` times in a row (each one sees the topics of the previous ones).
    A failed video doesn't stop the rest; the job fails only if none was made."""
    import create
    count = _count(args)
    topics: list[str] = []
    errors: list[str] = []
    last = None
    def report(stage: str, done: str | None = None) -> None:
        if done:
            worm.log(done)
        worm.set_state("creando", stage=stage)
        progress(stage=stage)

    for _ in range(count):
        try:
            last = create.create_auto(report=report, finder=finder)
            topics.append(last["topic"])
            worm.log(f"Armé «{last['topic']}» y quedó en la cola", kind="creado", post_id=last["id"])
            worm.clear_problem("claude")
        except Exception as exc:  # noqa: BLE001 - the app shows whatever went wrong
            errors.append(str(exc)[:400])
            _worm_failed("create", str(exc), FAILED["create"])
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
    if kind == "rebrand":
        return {"formato": args[0]}
    return {}


def _work(kind: str, args: list[str], studio: tiktok.Studio, finder: pinterest.Finder,
          progress: Callable[..., None], scout=None):
    if kind == "hunt":
        import tendencias
        return tendencias.hunt(store.load_config(), scout or tendencias.SCOUT)
    if kind == "rebrand":
        return _rebrand(args[0])
    if kind == "create":
        return _create(args, finder, progress)
    if kind == "metrics":
        return publisher.refresh_metrics(studio)
    if kind == "publish":
        return publisher.publish(args[0], studio)
    if kind == "rehearse":
        return publisher.rehearse(args[0], studio)
    raise ValueError(f"Trabajo desconocido: {kind}")


QUEUED = ("borrador", "listo", "error")


def _rebrand(formato_id: str) -> dict:
    """The formato redone with the Marca, then its posts that haven't gone out yet rendered again with it."""
    import formatos
    import render
    import tendencias
    formato = tendencias.rebrand(formato_id, store.load_config())
    redone, failed = 0, []
    for post in store.list_posts():
        if formatos.of_post(post) == formato_id and post["status"] in QUEUED:
            try:
                render.render_post(post["id"])
                redone += 1
            except Exception as exc:  # noqa: BLE001 - one post failing doesn't undo the formato
                failed.append(f"{post['topic']}: {str(exc)[:120]}")
    said = f"Le apliqué tu marca al formato «{formato['name']}»"
    if redone:
        said += f" y rehíce {redone} post{'s' if redone > 1 else ''} de la cola"
    if failed:
        said += f" (no pude rehacer: {'; '.join(failed)})"
    return {"formato": formato, "message": said, "redone": redone}


def _summary(kind: str, result: dict) -> dict:
    """What the finished job leaves in its state file."""
    if kind == "create":
        return {"post_id": result["id"], "topic": result["topic"]}
    if kind == "metrics":
        return {"read": result["read"], "matched": result["matched"], "message": result.get("message", "")}
    if kind == "publish":
        return {"status": result["status"], "message": result.get("last_error") or ""}
    if kind == "hunt":
        return {"message": result["said"], "formato": result["formato"] and result["formato"]["id"]}
    return {"message": result.get("message", "")} if result else {}


# ---------- telling the worm ----------

def _worm_failed(kind: str, error: str, what: str, post_id: str | None = None) -> None:
    """A blocking error becomes the worm's problem; any other is just logged (the next try may work)."""
    fix = worm.blocking(error)
    if fix:
        worm.problem(fix[0], needs=fix[1])
    else:
        worm.log(f"{what}: {error[:300]}", kind="error", post_id=post_id)


def _worm_finished(kind: str, result) -> None:
    if kind == "metrics":
        worm.log(f"Leí las métricas de {result['read']} publicaciones", kind="medido")
        worm.clear_problem("chrome")
    elif kind == "publish":
        if result["status"] == "publicado":
            worm.log(f"Publiqué «{result['topic']}»", kind="publicado", post_id=result["id"])
            worm.clear_problem("chrome")
        else:
            _worm_failed(kind, result.get("last_error") or "falló", f"No pude publicar «{result['topic']}»", result["id"])
    elif kind == "hunt":
        worm.log(result["said"], kind="formato" if result["formato"] else "info")
        worm.clear_problem("chrome")
    elif kind == "rebrand":
        worm.log(result["message"], kind="formato")
        worm.clear_problem("claude")
    elif kind == "rehearse":
        worm.log(f"Ensayé la subida de «{result.get('topic', '')}»".replace(" «»", ""), kind="info")
        worm.clear_problem("chrome")


# ---------- running ----------

def run(kind: str, *args: str, studio: tiktok.Studio = tiktok.CHROME, finder: pinterest.Finder = pinterest.CHROME,
        scout=None):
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
    worm.set_state(WORM_STATE[kind], stage="tema" if kind == "create" else None,
                   post_id=args[0] if kind in ("publish", "rehearse") else None)

    def finish(state: dict) -> None:
        with lock:
            finished.set()
            store.write_json(file, state)

    try:
        result = _work(kind, list(args), studio, finder, progress, scout)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - recorded for the app, then raised
        finish({**job, "state": "error", "finished": store.now(), "message": str(exc)[:400]})
        if kind != "create":  # create already told the worm about each failed video
            _worm_failed(kind, str(exc), FAILED[kind], args[0] if args else None)
        worm.rest()
        raise
    _worm_finished(kind, result)
    worm.rest()
    # A batch of videos that partly failed says so in its message.
    finish({**job, "state": "done", "finished": store.now(),
            "message": " | ".join(job.get("errors") or [])[:400], **_summary(kind, result)})
    return result


def start(kind: str, *args: str) -> None:
    """Launches `python jobs.py <kind> <args>` detached from the app, logging to data/publicador.log.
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
    kinds = {"publish": 1, "rehearse": 1, "metrics": 0, "hunt": 0, "rebrand": 1}
    if argv and argv[0] in kinds and len(argv) == kinds[argv[0]] + 1:
        result = run(argv[0], *argv[1:])
    elif argv and argv[0] == "create" and len(argv) in (1, 2):
        result = run("create", *argv[1:])
    else:
        raise SystemExit("Uso: python jobs.py publish <id> | rehearse <id> | create [cantidad] | metrics | hunt | rebrand <id>")
    print(json.dumps(_summary(argv[0], result), ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
