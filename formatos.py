"""Formatos: the recipes the worm makes posts with, and which one comes next.

Two come with the app (de fábrica) and are made by code: `carrusel` (photo carousel, render.py) and `frases` (the
typed-hook video, render_video.py). The rest are learned (aprendidos) from viral TikTok videos by tendencias.py: each
one is a folder data/formatos/<id>/ with

    formato.json    what it is: name, kind (carrusel | video), size, duration or slides, how many pictures and what
                    kind, the schema of its content, an example, its sound and the video it came from
    plantilla.html  the page that draws it (see render_formato.py for its contract)

A formato is active (in rotation) or not. The worm takes turns among the active ones (next_formato): a learned
formato nobody used yet goes first, so a new trend comes out while it's still a trend; otherwise the one used least
recently. A learned formato is retired after `trends.max_uses` posts (trends wear out); you can turn it on again.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import store

FOLDER = store.DATA / "formatos"
KINDS = ("carrusel", "video")
# Page sizes a learned formato may have, in pixels.
SIZES = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350)}
MAX_SECONDS = 30
MIN_SECONDS = 5
MAX_IMAGES = 8
MAX_SLIDES = 10

BUILTINS = {
    "carrusel": {"name": "Carrusel clásico", "kind": "carrusel",
                 "description": "Fotos verticales con un gancho, puntos y cierre en texto estilo TikTok."},
    "frases": {"name": "Video de frases", "kind": "video",
               "description": "Cuadrado, ~11 s: gancho tipeado y frases cortas sobre fotos en blanco y negro, "
                              "cortado al ritmo del sonido."},
}


def folder(formato_id: str) -> Path:
    return FOLDER / store.slugify(formato_id, 80)


def template_path(formato_id: str) -> Path:
    return folder(formato_id) / "plantilla.html"


def _read(formato_id: str) -> dict | None:
    try:
        return json.loads((folder(formato_id) / "formato.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _builtin(formato_id: str) -> dict:
    saved = _read(formato_id) or {}
    return {"id": formato_id, "builtin": True, **BUILTINS[formato_id], "active": saved.get("active", True)}


def get(formato_id: str) -> dict | None:
    if formato_id in BUILTINS:
        return _builtin(formato_id)
    found = _read(formato_id) if formato_id else None
    return found if found and found.get("id") == formato_id else None


def load_all() -> list[dict]:
    """The built-in formatos, then the learned ones, newest first."""
    learned = []
    if FOLDER.exists():
        for path in FOLDER.glob("*/formato.json"):
            item = _read(path.parent.name)
            if item and not item.get("builtin") and item.get("id") == path.parent.name:
                learned.append(item)
    learned.sort(key=lambda f: f.get("created") or "", reverse=True)
    return [_builtin(k) for k in BUILTINS] + learned


def save(formato: dict) -> dict:
    store.write_json(folder(formato["id"]) / "formato.json", formato)
    return formato


def set_active(formato_id: str, active: bool, reason: str | None = None) -> dict:
    formato = get(formato_id)
    if formato is None:
        raise ValueError(f"No existe el formato {formato_id}")
    formato["active"] = bool(active)
    if formato.get("builtin"):
        store.write_json(folder(formato_id) / "formato.json", {"id": formato_id, "builtin": True, "active": active})
        return formato
    formato["retired"] = None if active else reason
    return save(formato)


def delete(formato_id: str) -> None:
    if formato_id in BUILTINS:
        raise ValueError("Los formatos de fábrica no se borran: apagalos")
    if get(formato_id) is None:
        raise ValueError(f"No existe el formato {formato_id}")
    shutil.rmtree(folder(formato_id), ignore_errors=True)


def new_id(name: str, now: datetime | None = None) -> str:
    base = f"{(now or datetime.now()):%Y%m%d}-{store.slugify(name, 40) or 'formato'}"
    candidate, n = base, 2
    while candidate in BUILTINS or (FOLDER / candidate).exists():
        candidate, n = f"{base}-{n}", n + 1
    return candidate


# ---------- posts and formatos ----------

def of_post(post: dict) -> str:
    """The formato a post was made with. Posts from before formatos: carousels and phrase videos."""
    return post.get("formato") or ("frases" if store.post_format(post) == "video" else "carrusel")


def uses(posts: list[dict]) -> dict[str, list[str]]:
    """Formato id → when each of its posts was created, newest first. `posts` newest first (store.list_posts)."""
    found: dict[str, list[str]] = {}
    for post in posts:
        found.setdefault(of_post(post), []).append(post["created"])
    return found


def next_formato(formatos: list[dict], posts: list[dict]) -> dict:
    """The formato of the next post: among the active ones, a learned one never used (the newest), else the one
    whose last use is the oldest (never used first, in list order). With none active, the classic carousel."""
    active = [f for f in formatos if f.get("active")]
    if not active:
        return _builtin("carrusel")
    used = uses(posts)
    fresh = [f for f in active if not f.get("builtin") and not used.get(f["id"])]
    if fresh:
        return max(fresh, key=lambda f: f.get("created") or "")
    return min(active, key=lambda f: (used.get(f["id"]) or [""])[0])


def retire_if_used_up(formato_id: str, posts: list[dict], max_uses: int) -> bool:
    """A learned formato that already made `max_uses` posts goes out of rotation. True if it was retired now."""
    formato = get(formato_id)
    if not formato or formato.get("builtin") or not formato.get("active"):
        return False
    if len(uses(posts).get(formato_id, [])) < max_uses:
        return False
    set_active(formato_id, False, f"Ya armé {max_uses} posts con este formato")
    return True


def preview_files(formato_id: str) -> list[Path]:
    """The stills of the test render (prueba/01.png…), to show the formato in the app."""
    found = folder(formato_id) / "prueba"
    return sorted(found.glob("*.png")) if found.exists() else []
