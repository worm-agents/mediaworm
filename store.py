"""Everything MediaWorm keeps on disk: settings, the image library, music and posts.

All of it lives in this folder (config.json and data/), which is gitignored: nothing leaves the computer.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import settings

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
IMAGES = DATA / "imagenes"
MUSIC = DATA / "musica"
SOUNDS = DATA / "sonidos"
POSTS = DATA / "posts"
CONFIG = ROOT / "config.json"
CONFIG_EXAMPLE = ROOT / "config.example.json"
METRICS_HISTORY = DATA / "metricas.jsonl"

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MUSIC_EXTENSIONS = {".mp3", ".m4a", ".wav", ".aac"}


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_json(path: Path, value) -> None:
    """Atomic write: a crash mid-save never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
    # On Windows the rename is refused while another process or thread has the target open for reading
    # (the app polling a job's state): that lasts milliseconds, so try again briefly.
    for attempt in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 49:
                os.unlink(tmp)
                raise
            time.sleep(0.02)


def _merge(defaults: dict, saved: dict) -> dict:
    merged = dict(defaults)
    for key, value in saved.items():
        merged[key] = _merge(defaults[key], value) if isinstance(defaults.get(key), dict) and isinstance(value, dict) else value
    return merged


# ---------- settings ----------

def load_config() -> dict:
    """config.json over the defaults of config.example.json, normalized (see settings.py)."""
    config = json.loads(CONFIG_EXAMPLE.read_text(encoding="utf-8"))
    if CONFIG.exists():
        config = _merge(config, json.loads(CONFIG.read_text(encoding="utf-8")))
    return settings.normalize(config)


def save_config(config: dict) -> None:
    write_json(CONFIG, config)


# ---------- files: images and music ----------

def slugify(text: str, limit: int) -> str:
    """'Séneca y el tiempo' → 'seneca-y-el-tiempo'."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")[:limit].strip("-")


def safe_name(name: str, extensions: set[str]) -> str:
    """A file name that is safe on Windows and in deck files: lowercase words, digits and hyphens."""
    path = Path(name)
    ext = path.suffix.lower()
    if ext == ".jpeg":
        ext = ".jpg"
    if ext not in extensions:
        raise ValueError(f"Formato no soportado: {path.suffix or 'sin extensión'}")
    stem = slugify(path.stem, 60) or "archivo"
    return stem + ext


def unique_path(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    stem, ext = target.stem, target.suffix
    counter = 2
    while target.exists():
        target = folder / f"{stem}-{counter}{ext}"
        counter += 1
    return target


def add_file(folder: Path, name: str, data: bytes, extensions: set[str]) -> Path:
    target = unique_path(folder, safe_name(name, extensions))
    target.write_bytes(data)
    return target


def list_files(folder: Path, extensions: set[str]) -> list[Path]:
    if not folder.exists():
        return []
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in extensions]
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def list_images() -> list[Path]:
    return list_files(IMAGES, IMAGE_EXTENSIONS)


def list_music() -> list[Path]:
    return list_files(MUSIC, MUSIC_EXTENSIONS)


def load_sound(name: str) -> dict:
    """A sound for videos: data/sonidos/<name>.json (its duration, drop, typing spots and hits, see sonido.py)
    plus the audio it names, as {"duration", "drop", "typing", "hits", "path"}. Raises ValueError if it isn't there."""
    if not re.fullmatch(r"[a-z0-9-]+", name or ""):
        raise ValueError("Nombre de sonido inválido")
    meta = SOUNDS / f"{name}.json"
    try:
        sound = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"No encuentro el sonido «{name}» en data/sonidos") from exc
    sound["path"] = SOUNDS / sound["file"]
    if not sound["path"].exists():
        raise ValueError(f"Falta el audio del sonido «{name}»: {sound['path'].name}")
    return sound


def list_sounds() -> list[dict]:
    """The sounds for videos in data/sonidos: [{"name", "duration"}], by name."""
    found = []
    for meta in sorted(SOUNDS.glob("*.json")) if SOUNDS.exists() else []:
        try:
            sound = load_sound(meta.stem)
        except ValueError:
            continue
        found.append({"name": meta.stem, "duration": sound.get("duration")})
    return found


def delete_file(folder: Path, name: str) -> None:
    target = (folder / name).resolve()
    if target.parent != folder.resolve():
        raise ValueError("Ruta inválida")
    target.unlink(missing_ok=True)


# ---------- posts ----------

def post_dir(post_id: str) -> Path:
    if not re.fullmatch(r"[a-z0-9-]+", post_id or ""):
        raise ValueError("Id de publicación inválido")
    return POSTS / post_id


FORMATS = ("carrusel", "video")


def post_format(post: dict) -> str:
    """carrusel or video. Posts from before videos existed have no format: they are carousels."""
    return post.get("format") or "carrusel"


def new_post(topic: str, deck: dict, fmt: str = "carrusel") -> dict:
    if fmt not in FORMATS:
        raise ValueError(f"Formato desconocido: {fmt}")
    slug = slugify(topic, 40) or "post"
    post = {
        "id": f"{datetime.now():%Y%m%d-%H%M}-{slug}-{secrets.token_hex(2)}",
        "topic": topic,
        "format": fmt,
        "created": now(),
        "status": "borrador",
        "deck": deck,
        "slides": [],
        "video": None,
        "published_at": None,
        "tiktok_url": None,
        "metrics": None,
        "log": [],
    }
    save_post(post)
    return post


def save_post(post: dict) -> None:
    write_json(post_dir(post["id"]) / "post.json", post)


def load_post(post_id: str) -> dict | None:
    path = post_dir(post_id) / "post.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def list_posts() -> list[dict]:
    if not POSTS.exists():
        return []
    posts = []
    for path in POSTS.glob("*/post.json"):
        try:
            posts.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return sorted(posts, key=lambda p: p["created"], reverse=True)


def delete_post(post_id: str) -> None:
    shutil.rmtree(post_dir(post_id), ignore_errors=True)


def log(post: dict, message: str) -> None:
    post.setdefault("log", []).append({"at": now(), "message": message})


def update_post(post_id: str, **changes) -> dict:
    """Reloads the post before changing it, so a background job and the app don't overwrite each other.
    Raw write: status changes go through lifecycle.py."""
    post = load_post(post_id)
    if post is None:
        raise ValueError(f"No existe la publicación {post_id}")
    message = changes.pop("log_message", None)
    post.update(changes)
    if message:
        log(post, message)
    save_post(post)
    return post


def record_metrics_snapshot(rows: list[dict]) -> None:
    """Keeps every metrics read, one JSON line each, to chart growth later."""
    METRICS_HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with METRICS_HISTORY.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": now(), "posts": rows}, ensure_ascii=False) + "\n")


def latest_metrics_snapshot() -> dict | None:
    """The last metrics read (that found posts) of the whole TikTok account: {"at": ..., "posts": [...]}, or None."""
    if not METRICS_HISTORY.exists():
        return None
    for line in reversed(METRICS_HISTORY.read_text(encoding="utf-8").splitlines()):
        try:
            snapshot = json.loads(line)
        except json.JSONDecodeError:
            continue
        if snapshot.get("posts"):  # an empty read is a failed one, not an account with no posts
            return snapshot
    return None
