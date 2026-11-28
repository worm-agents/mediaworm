"""The MediaWorm app: a FastAPI server on 127.0.0.1 with its own page (web/), over the same modules the worm uses.

    .venv\\Scripts\\python -m uvicorn web:app --host 127.0.0.1 --port 8502

The page polls the JSON API below; nothing here does the worm's work on a schedule (that's automation.py).
Long actions (writing a post again, making one of yours) run in the request and take a minute or two.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import automation
import create
import deck
import jobs
import lifecycle
import llm
import photos
import render
import settings
import store
import worm

WEB = Path(__file__).resolve().parent / "web"
# Posts that can be edited, written again or discarded: not while publishing, never once published.
EDITABLE = ("borrador", "listo", "error")

app = FastAPI(title="MediaWorm", docs_url=None, redoc_url=None)


@app.middleware("http")
async def no_stale_pages(request: Request, call_next):
    """The page, its scripts and the API are always asked again (with their ETag), so a browser never runs old
    JavaScript after the code changes."""
    response = await call_next(request)
    if not request.url.path.startswith("/media/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# ---------- shapes ----------

class Pause(BaseModel):
    paused: bool


class Knobs(BaseModel):
    times: list[str] | None = None
    days: list[int] | None = None
    rumbo: str | None = None
    buffer: int | None = None


class SlideText(BaseModel):
    text: str = ""
    title: str = ""
    body: str = ""


class PostEdit(BaseModel):
    slides: list[SlideText]
    caption: str = ""
    hashtags: list[str] | str = Field(default_factory=list)


class NewPost(BaseModel):
    topic: str
    images: list[str]
    notes: str = ""


# ---------- helpers ----------

def _slide_urls(post: dict) -> list[str]:
    stamp = (post.get("log") or [{}])[-1].get("at", "")
    return [f"/media/posts/{post['id']}/{Path(p).name}?v={stamp}" for p in post.get("slides") or []]


def _summary(post: dict, slot: datetime | None = None) -> dict:
    return {"id": post["id"], "topic": post["topic"], "status": post["status"], "label": lifecycle.label(post),
            "created": post["created"], "published_at": post.get("published_at"), "tiktok_url": post.get("tiktok_url"),
            "slot": slot.isoformat(timespec="minutes") if slot else None, "thumb": (_slide_urls(post) or [None])[0],
            "last_error": post.get("last_error"), "views": (post.get("metrics") or {}).get("views")}


def _editable(post_id: str) -> dict:
    try:
        post = store.load_post(post_id)
    except ValueError:
        post = None
    if post is None:
        raise HTTPException(404, "No existe esa publicación")
    if post["status"] not in EDITABLE:
        raise HTTPException(409, f"No se puede tocar una publicación «{lifecycle.label(post)}»")
    return post


_task = {"checked": 0.0, "installed": False}


def _task_installed() -> bool:
    """Asking Windows takes a moment and the page asks every few seconds: the answer is kept for a minute."""
    if time.monotonic() - _task["checked"] > 60:
        _task.update(checked=time.monotonic(), installed=automation.task_installed())
    return _task["installed"]


def _save_worm(changes: dict) -> dict:
    config = store.load_config()
    config["worm"].update({k: v for k, v in changes.items() if v is not None})
    settings.normalize(config)
    store.save_config(config)
    return config["worm"]


# ---------- the worm ----------

@app.get("/api/worm")
def get_worm() -> dict:
    now = worm.current()
    step = automation.next_step()
    knobs = store.load_config()["worm"]
    return {"state": now, "sentence": worm.sentence(now, step), "next": step,
            "knobs": {k: knobs[k] for k in ("paused", "times", "days", "rumbo", "buffer")},
            "task_installed": _task_installed()}


@app.post("/api/worm/pause")
def set_pause(body: Pause) -> dict:
    knobs = _save_worm({"paused": body.paused})
    if body.paused:
        worm.log("Me pusiste en pausa", kind="pausa")
        if worm.current()["state"] in ("durmiendo", "con_problema"):
            worm.set_state("pausado")
    else:
        worm.log("Me reanudaste: sigo con lo mío", kind="pausa")
        if worm.current()["state"] == "pausado":
            worm.set_state("durmiendo")
    return {"paused": knobs["paused"]}


@app.put("/api/worm/knobs")
def set_knobs(body: Knobs) -> dict:
    knobs = _save_worm(body.model_dump())
    return {k: knobs[k] for k in ("paused", "times", "days", "rumbo", "buffer")}


@app.get("/api/activity")
def get_activity(n: int = 40) -> list[dict]:
    return worm.recent(max(1, min(n, 200)))


@app.get("/api/timeline")
def get_timeline() -> dict:
    """What comes (the queue, with the time each one goes out), what's being made now, what went out, and
    what needs a look."""
    config = store.load_config()
    jobs.release_stuck_publishing()
    posts = store.list_posts()
    ready = lifecycle.queue(posts)
    auto = config["worm"]
    slots = [] if auto["paused"] or not auto["times"] else automation.upcoming_slots(
        datetime.now(), auto, len(ready), automation.load_state()["done_slots"])
    now = worm.current()
    job = jobs.status("create")
    creating = {"stage": now.get("stage"), "since": now.get("since"), "topics": job.get("topics", [])} \
        if now["state"] == "creando" else None
    return {
        "creating": creating,
        "queue": [_summary(p, slots[i] if i < len(slots) else None) for i, p in enumerate(ready)],
        "published": [_summary(p) for p in sorted(lifecycle.published_posts(posts),
                                                  key=lambda p: p.get("published_at") or "", reverse=True)[:12]],
        "review": [_summary(p) for p in lifecycle.to_review(posts)],
        "buffer": auto["buffer"],
    }


# ---------- posts ----------

@app.get("/api/posts/{post_id}")
def get_post(post_id: str) -> dict:
    try:
        post = store.load_post(post_id)
    except ValueError:
        post = None
    if post is None:
        raise HTTPException(404, "No existe esa publicación")
    return {**_summary(post), "deck": post["deck"], "slides": _slide_urls(post), "log": post.get("log", []),
            "editable": post["status"] in EDITABLE}


@app.put("/api/posts/{post_id}")
def edit_post(post_id: str, body: PostEdit) -> dict:
    post = _editable(post_id)
    try:
        create.edit_texts(post_id, [s.model_dump() for s in body.slides], body.caption, body.hashtags)
    except (ValueError, render.RenderError) as exc:
        raise HTTPException(422, str(exc)) from exc
    worm.log(f"Editaste los textos de «{post['topic']}»", kind="vos", post_id=post_id)
    return get_post(post_id)


@app.post("/api/posts/{post_id}/redo")
def redo_post(post_id: str) -> dict:
    post = _editable(post_id)
    try:
        create.rewrite(post_id)
    except (ValueError, llm.LLMError, render.RenderError) as exc:
        raise HTTPException(422, str(exc)) from exc
    worm.log(f"Me pediste rehacer «{post['topic']}»: escribí los textos de nuevo", kind="vos", post_id=post_id)
    return get_post(post_id)


@app.delete("/api/posts/{post_id}")
def discard_post(post_id: str) -> dict:
    post = _editable(post_id)
    store.delete_post(post_id)
    worm.log(f"Descartaste «{post['topic']}»: armo otro para mantener el colchón", kind="vos")
    return {"deleted": post_id}


@app.post("/api/posts")
def add_post(body: NewPost) -> dict:
    """«Meter uno mío»: your topic and pictures, written and rendered now, into the queue."""
    topic = body.topic.strip()
    if not topic:
        raise HTTPException(422, "Escribí un tema")
    library = {p.name for p in store.list_images()}
    missing = [n for n in body.images if n not in library]
    if not body.images or missing:
        raise HTTPException(422, "Elegí fotos de la biblioteca" + (f" (no están: {', '.join(missing)})" if missing else ""))
    try:
        post = create.create(topic, body.images, body.notes.strip(), log_message="Metido a mano")
    except (ValueError, llm.LLMError, render.RenderError) as exc:
        raise HTTPException(422, str(exc)) from exc
    worm.log(f"Metiste «{topic}» en la cola", kind="vos", post_id=post["id"])
    return get_post(post["id"])


@app.post("/api/posts/{post_id}/requeue")
def requeue_post(post_id: str) -> dict:
    """A post left «Para revisar» goes back to the queue (check on TikTok first that it didn't go out)."""
    post = _editable(post_id)
    try:
        render.render_post(post_id)
        lifecycle.requeue(post_id, "Vuelta a la cola a mano")
    except (render.RenderError, lifecycle.TransitionError) as exc:
        raise HTTPException(422, str(exc)) from exc
    worm.log(f"Volviste a poner «{post['topic']}» en la cola", kind="vos", post_id=post_id)
    return get_post(post_id)


@app.post("/api/posts/{post_id}/mark-error")
def mark_post_error(post_id: str) -> dict:
    """A post stuck «Publicando…» after its run was cut: out of the queue, to be checked by hand."""
    post = store.load_post(post_id) if _valid_id(post_id) else None
    if post is None:
        raise HTTPException(404, "No existe esa publicación")
    try:
        lifecycle.mark_error(post_id, "Marcado como error a mano")
    except lifecycle.TransitionError as exc:
        raise HTTPException(409, str(exc)) from exc
    return get_post(post_id)


def _valid_id(post_id: str) -> bool:
    try:
        store.post_dir(post_id)
    except ValueError:
        return False
    return True


# ---------- results ----------

@app.get("/api/results")
def get_results() -> dict:
    """The account's numbers from the last TikTok Studio read, views per post, and every MediaWorm post."""
    posts = store.list_posts()
    published = lifecycle.published_posts(posts)
    snapshot = store.latest_metrics_snapshot()
    rows = (snapshot or {}).get("posts") or []
    # The account's posts as of the last read, plus what MediaWorm published since.
    newer = [p for p in published if snapshot and (p.get("published_at") or "") > snapshot["at"]]
    views = sum(r.get("views", 0) for r in rows)
    likes = sum(r.get("likes", 0) for r in rows)
    comments = sum(r.get("comments", 0) for r in rows)
    today = datetime.now().date().isoformat()
    job = jobs.status("metrics")
    return {
        "read_at": snapshot["at"] if snapshot else None,
        "totals": {
            "published": len(rows) + len(newer) if snapshot else len(published),
            "published_today": sum(1 for p in published if (p.get("published_at") or "")[:10] == today),
            "ready": len(lifecycle.queue(posts)),
            "views": views if rows else None,
            "views_per_post": round(views / len(rows)) if rows else None,
            "likes": likes if rows else None,
            "engagement": round((likes + comments) / views * 100, 1) if views else None,
        },
        "per_post": _per_post(rows, snapshot["at"] if snapshot else ""),
        "posts": [{**_summary(p), "sound": p.get("sound"), "metrics": p.get("metrics")} for p in
                  sorted(posts, key=lambda p: p.get("published_at") or p["created"], reverse=True)],
        "job": {k: job.get(k) for k in ("state", "started", "finished", "message")},
    }


def _studio_date(text: str, read_at: datetime) -> datetime | None:
    """TikTok Studio's dates as it shows them: 'Nov 25, 10:02 PM' (this year), 'Jan 8, 2025' or ISO."""
    text = (text or "").strip()
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError:
        pass
    for pattern, has_year in (("%b %d, %I:%M %p", False), ("%b %d, %Y", True), ("%b %d", False)):
        try:
            parsed = datetime.strptime(text if has_year else f"{read_at.year} {text}",
                                       pattern if has_year else f"%Y {pattern}")
        except ValueError:
            continue
        if not has_year and parsed > read_at:  # a December post read in January
            parsed = parsed.replace(year=parsed.year - 1)
        return parsed
    return None


def _per_post(rows: list[dict], read_at: str) -> list[dict]:
    """The read's posts, oldest first (Studio lists them newest first), each with its date as ISO when it's readable."""
    at = datetime.fromisoformat(read_at).replace(tzinfo=None) if read_at else datetime.now()
    out = []
    for row in reversed(rows):
        when = _studio_date(row.get("date", ""), at)
        out.append({"date": when.isoformat(timespec="minutes") if when else None, "date_text": row.get("date", ""),
                    "description": row.get("description", ""), "views": row.get("views", 0),
                    "likes": row.get("likes", 0), "comments": row.get("comments", 0), "url": row.get("url")})
    if all(r["date"] for r in out):
        out.sort(key=lambda r: r["date"])
    return out


@app.post("/api/metrics/refresh")
def refresh_metrics() -> dict:
    """Claude opens TikTok Studio in your Chrome and reads the numbers, in the background (a minute or two)."""
    try:
        jobs.start("metrics")
    except jobs.JobBusy as exc:
        raise HTTPException(409, "Ya estoy leyendo las métricas") from exc
    except OSError as exc:
        raise HTTPException(500, str(exc)) from exc
    worm.log("Me pediste leer las métricas", kind="vos")
    return {"started": True}


# ---------- photos ----------

MAX_UPLOAD = 30 * 1024 * 1024


class Links(BaseModel):
    links: list[str]


class PhotoSettings(BaseModel):
    auto_search: bool | None = None
    boards: list[str] | None = None


class Board(BaseModel):
    url: str


@app.get("/api/images")
def get_images() -> list[dict]:
    images = store.list_images()
    used = photos.usage(store.list_posts())
    index = photos.load_index()["photos"]
    return [{"name": p.name, "url": f"/media/imagenes/{p.name}", "used_in": used.get(p.name, []),
             "description": index.get(p.name, {}).get("description", ""),
             "source": index.get(p.name, {}).get("source", ""),
             "pin": index.get(p.name, {}).get("pin")} for p in images]


async def _upload(request: Request, folder: Path, name: str, extensions: set[str]) -> str:
    data = await request.body()
    if not data:
        raise HTTPException(422, "El archivo está vacío")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "El archivo es demasiado grande")
    try:
        return store.add_file(folder, name, data, extensions).name
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/images/upload")
async def upload_image(request: Request, name: str) -> dict:
    """One picture per request, the raw file as the body and its name in the query."""
    saved = await _upload(request, store.IMAGES, name, store.IMAGE_EXTENSIONS)
    return {"name": saved}


@app.post("/api/images/links")
def add_image_links(body: Links) -> list[dict]:
    results = photos.add_links(body.links)
    saved = sum(1 for r in results if "name" in r)
    if saved:
        worm.log(f"Guardaste {saved} {'foto' if saved == 1 else 'fotos'} de Pinterest", kind="vos")
    return results


@app.delete("/api/images/{name}")
def delete_image(name: str) -> dict:
    """A picture a post still waiting to go out uses can't be deleted (its slides would be lost if it's redone)."""
    if name not in {p.name for p in store.list_images()}:
        raise HTTPException(404, "No existe esa foto")
    waiting = [p for p in store.list_posts() if p["status"] != "publicado"
               and name in {s.get("image") for s in p["deck"].get("slides", [])}]
    if waiting:
        raise HTTPException(409, f"La usa «{waiting[0]['topic']}», que todavía no salió: descartalo primero")
    store.delete_file(store.IMAGES, name)
    photos.forget(name)
    return {"deleted": name}


@app.get("/api/photos")
def get_photos() -> dict:
    config = store.load_config()
    return {"auto_search": config["photos"]["auto_search"], "boards": photos.boards_status(config)}


@app.put("/api/photos")
def set_photos(body: PhotoSettings) -> dict:
    config = store.load_config()
    config["photos"].update(body.model_dump(exclude_none=True))
    settings.normalize(config)
    store.save_config(config)
    return get_photos()


@app.post("/api/photos/boards")
def add_board(body: Board) -> dict:
    url = body.url.strip()
    if not re.match(r"https?://([a-z]+\.)?(pinterest\.[a-z.]+|pin\.it)/", url, re.IGNORECASE):
        raise HTTPException(422, "Pegá el link de un tablero de Pinterest")
    config = store.load_config()
    config["photos"]["boards"].append(url)
    settings.normalize(config)
    store.save_config(config)
    return get_photos()


@app.delete("/api/photos/boards")
def remove_board(url: str) -> dict:
    config = store.load_config()
    if url not in config["photos"]["boards"]:
        raise HTTPException(404, "Ese tablero no está en la lista")
    config["photos"]["boards"].remove(url)
    store.save_config(config)
    return get_photos()


@app.post("/api/photos/sync")
def sync_boards() -> dict:
    """The worm reads the boards on its next pass (within a few minutes): it's the one that drives Chrome."""
    boards = store.load_config()["photos"]["boards"]
    if not boards:
        raise HTTPException(422, "No hay tableros para revisar")
    photos.sync_soon(boards)
    worm.log("Me pediste revisar los tableros: lo hago en la próxima pasada", kind="vos")
    return get_photos()


# ---------- settings ----------

class Closing(BaseModel):
    enabled: bool | None = None
    brand: str | None = None
    link: str | None = None


class Account(BaseModel):
    tiktok_handle: str | None = None
    niche: str | None = None
    language: str | None = None
    tone: str | None = None
    instructions: str | None = None
    context: str | None = None


class Carousel(BaseModel):
    slides: int | None = None
    text_position: str | None = None
    fixed_hashtags: list[str] | str | None = None
    closing: Closing | None = None


class Sound(BaseModel):
    name: str
    artist: str = ""
    active: bool = True


class Music(BaseModel):
    mode: str | None = None
    mp3: str | None = None
    seconds_per_slide: float | None = None
    sounds: list[Sound] | None = None
    rotation: str | None = None


class Publishing(BaseModel):
    visibility: str | None = None
    allow_comments: bool | None = None


class Models(BaseModel):
    writer: str | None = None
    browser: str | None = None
    claude_profile: str | None = None


class Rhythm(BaseModel):
    pass_every_minutes: int | None = Field(None, ge=1, le=1440)
    metrics_every_hours: float | None = Field(None, ge=0)


class Settings(BaseModel):
    account: Account | None = None
    carousel: Carousel | None = None
    music: Music | None = None
    publishing: Publishing | None = None
    models: Models | None = None
    worm: Rhythm | None = None


SETTINGS = ("account", "carousel", "music", "publishing", "models")


def _settings_view(config: dict) -> dict:
    return {**{k: config[k] for k in SETTINGS},
            "worm": {k: config["worm"][k] for k in ("pass_every_minutes", "metrics_every_hours")},
            "options": {"mp3": [p.name for p in store.list_music()], "max_slides": deck.LIMITS["max_slides"],
                        "min_slides": deck.LIMITS["min_slides"] + 1,
                        "profiles": llm.profiles(), "inherited_email": llm.profile_email(llm.inherited_profile())},
            "task_installed": _task_installed()}


@app.get("/api/settings")
def get_settings() -> dict:
    return _settings_view(store.load_config())


@app.put("/api/settings")
def set_settings(body: Settings) -> dict:
    """Only the sections and fields sent change. A new pass frequency reinstalls the Windows task."""
    config = store.load_config()
    before = config["worm"]["pass_every_minutes"]
    for section, changes in body.model_dump(exclude_none=True).items():
        if section == "carousel" and "closing" in changes:
            config["carousel"]["closing"].update(changes.pop("closing"))
        config[section].update(changes)
    mp3 = config["music"]["mp3"]
    if mp3 and mp3 not in {p.name for p in store.list_music()}:
        raise HTTPException(422, f"No existe el MP3 «{mp3}»")
    profile = (config["models"].get("claude_profile") or "").strip()
    if profile and profile not in {p["path"] for p in llm.profiles()}:
        raise HTTPException(422, f"No hay una cuenta de Claude con sesión iniciada en «{profile}»")
    settings.normalize(config)
    store.save_config(config)
    view = _settings_view(config)
    if config["worm"]["pass_every_minutes"] != before and view["task_installed"]:
        try:
            automation.install_task()
        except RuntimeError as exc:
            raise HTTPException(500, f"Guardé, pero no pude reinstalar la tarea de Windows: {exc}") from exc
    return view


@app.post("/api/music/upload")
async def upload_music(request: Request, name: str) -> dict:
    saved = await _upload(request, store.MUSIC, name, store.MUSIC_EXTENSIONS)
    return {"name": saved}


@app.post("/api/task")
def install_task() -> dict:
    try:
        message = automation.install_task()
    except RuntimeError as exc:
        raise HTTPException(500, str(exc)) from exc
    _task["checked"] = 0.0
    return {"installed": True, "message": message}


@app.delete("/api/task")
def uninstall_task() -> dict:
    automation.uninstall_task()
    _task["checked"] = 0.0
    return {"installed": False}


# ---------- server ----------

ROOT = Path(__file__).resolve().parent
# Time the answer gets to reach the page before the server goes away.
EXIT_DELAY = 0.5


def _exit_soon() -> None:
    threading.Timer(EXIT_DELAY, lambda: os._exit(0)).start()


@app.post("/api/server/restart")
def restart_server() -> dict:
    """Starts launcher.pyw (it waits for the port to be free, then serves the code as it is on disk) and exits."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(pythonw if pythonw.exists() else sys.executable), str(ROOT / "launcher.pyw")], cwd=ROOT,
                     creationflags=flags, close_fds=True)
    _exit_soon()
    return {"restarting": True}


@app.post("/api/server/stop")
def stop_server() -> dict:
    """Turns the app off. The worm keeps going through the Windows task, which doesn't need the app."""
    _exit_soon()
    return {"stopped": True}


# ---------- files ----------

@app.get("/media/posts/{post_id}/{name}")
def post_slide(post_id: str, name: str) -> FileResponse:
    try:
        folder = store.post_dir(post_id) / "slides"
    except ValueError as exc:
        raise HTTPException(404) from exc
    return _file(folder, name)


@app.get("/media/imagenes/{name}")
def library_image(name: str) -> FileResponse:
    return _file(store.IMAGES, name)


def _file(folder: Path, name: str) -> FileResponse:
    target = (folder / name).resolve()
    if target.parent != folder.resolve() or not target.is_file():
        raise HTTPException(404)
    return FileResponse(target)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")
