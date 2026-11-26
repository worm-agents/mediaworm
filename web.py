"""The MediaWorm app: a FastAPI server on 127.0.0.1 with its own page (web/), over the same modules the worm uses.

    .venv\\Scripts\\python -m uvicorn web:app --host 127.0.0.1 --port 8502

The page polls the JSON API below; nothing here does the worm's work on a schedule (that's automation.py).
Long actions (writing a post again, making one of yours) run in the request and take a minute or two.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import automation
import create
import jobs
import lifecycle
import llm
import render
import settings
import store
import worm

WEB = Path(__file__).resolve().parent / "web"
# Posts that can be edited, written again or discarded: not while publishing, never once published.
EDITABLE = ("borrador", "listo", "error")

app = FastAPI(title="MediaWorm", docs_url=None, redoc_url=None)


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


@app.get("/api/images")
def get_images() -> list[dict]:
    import photos
    used = photos.usage(store.list_posts())
    described = photos.descriptions([p.name for p in store.list_images()])
    return [{"name": p.name, "url": f"/media/imagenes/{p.name}", "used_in": used.get(p.name, []),
             "description": described.get(p.name, "")} for p in store.list_images()]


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
