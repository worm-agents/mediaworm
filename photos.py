"""Where the worm's pictures come from: the library (data/imagenes), fed by pasted pin links and by Pinterest
boards synced once a day, and, when auto search is on, a Pinterest search for each topic.

    sync_boards(config)               downloads the new pins of the boards that are due (idempotent)
    photos_for(topic, notes, config)  the pictures for a post: searched if auto search is on (skipping pins
                                      already posted), otherwise (or if the search fails or falls short) picked
                                      from the library, unused first
    usage(posts)                      which posts used each picture

data/fotos.json remembers where each picture came from and what it shows (so Claude can pick by description,
since pin files are named by number), and when each board was last synced.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Callable

import pinterest
import store
import worm
import writer

INDEX = store.DATA / "fotos.json"
SYNC_EVERY = timedelta(days=1)
# A board that couldn't be read is tried again after this long, not on every pass.
RETRY_EVERY = timedelta(hours=2)

Download = Callable[..., object]  # pinterest.save_from_url(url, pin_url) -> Path


# ---------- the index ----------

def load_index() -> dict:
    """{"photos": {file name: {"pin", "source", "description", "added"}},
        "boards": {link: {"last_sync", "last_try"}}}."""
    try:
        index = json.loads(INDEX.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        index = {}
    index.setdefault("photos", {})
    index.setdefault("boards", {})
    return index


def save_index(index: dict) -> None:
    store.write_json(INDEX, index)


def descriptions(names: list[str]) -> dict[str, str]:
    photos = load_index()["photos"]
    return {n: photos[n]["description"] for n in names if photos.get(n, {}).get("description")}


def usage(posts: list[dict]) -> dict[str, list[str]]:
    """Picture name → ids of the posts that use it."""
    used: dict[str, list[str]] = {}
    for post in posts:
        deck = post.get("deck") or {}
        names = [s.get("image") for s in deck.get("slides", []) + deck.get("scenes", [])] + list(deck.get("images") or [])
        for name in dict.fromkeys(names):
            if name:
                used.setdefault(name, []).append(post["id"])
    return used


def used_pins(index: dict, used: set[str]) -> list[str]:
    """Pin numbers of the pictures already in a post, oldest added first, so a search can skip them."""
    entries = sorted((e for n, e in index["photos"].items() if n in used and e.get("pin")),
                     key=lambda e: e.get("added") or "")
    return list(dict.fromkeys(e["pin"] for e in entries))


def _save_pin(pin: dict, source: str, index: dict, download: Download) -> tuple[str, bool]:
    """The library name of the pin's picture, downloading it unless it's already there. (name, downloaded now)."""
    number = pinterest.pin_id(pin["pin_url"])
    if number:
        for name, entry in index["photos"].items():
            if entry.get("pin") == number and (store.IMAGES / name).exists():
                return name, False
    error: Exception | None = None
    for url in dict.fromkeys(u for u in (pin["image_url"], pin["pin_url"]) if u):
        try:
            path = download(url, pin["pin_url"])
            break
        except (pinterest.PinterestError, ValueError) as exc:
            error = exc
    else:
        raise error or pinterest.PinterestError("El pin no tiene link")
    index["photos"][path.name] = {"pin": number, "source": source, "description": pin["description"],
                                  "added": store.now()}
    return path.name, True


# ---------- boards ----------

def boards_due(config: dict, now: datetime | None = None) -> list[str]:
    now = now or datetime.now()
    synced = load_index()["boards"]
    due = []
    for board in config["photos"]["boards"]:
        seen = synced.get(board, {})
        if _within(seen.get("last_sync"), now, SYNC_EVERY) or _within(seen.get("last_try"), now, RETRY_EVERY):
            continue
        due.append(board)
    return due


def _within(when: str | None, now: datetime, span: timedelta) -> bool:
    return bool(when) and datetime.fromisoformat(when).replace(tzinfo=None) > now - span


def sync_boards(config: dict, finder: pinterest.Finder = pinterest.CHROME, now: datetime | None = None,
                download: Download | None = None) -> int:
    """Downloads the pins not in the library yet from the boards due for a sync. A board that can't be read is
    tried again on the next pass; a pin that can't be downloaded is skipped. Returns how many pictures are new."""
    download = download or pinterest.save_from_url
    total = 0
    for board in boards_due(config, now):
        try:
            pins = finder.board_pins(board, config)
        except pinterest.PinterestError as exc:
            worm.log(f"No pude leer el tablero {board}: {exc}", kind="error")
            index = load_index()
            index["boards"][board] = {**index["boards"].get(board, {}), "last_try": store.now()}
            save_index(index)
            continue
        index = load_index()
        new = failed = 0
        for pin in pins:
            try:
                new += _save_pin(pin, f"tablero: {board}", index, download)[1]
            except (pinterest.PinterestError, ValueError):
                failed += 1
        index["boards"][board] = {"last_sync": store.now(), "last_try": store.now()}
        save_index(index)
        total += new
        said = f"Revisé el tablero {board}: " + (f"bajé {new} fotos nuevas" if new else "no había fotos nuevas")
        worm.log(said + (f" ({failed} no se pudieron bajar)" if failed else ""), kind="fotos")
    return total


# ---------- the pictures for one post ----------

def photos_for(topic: str, notes: str, config: dict, finder: pinterest.Finder = pinterest.CHROME,
               download: Download | None = None, count: int | None = None) -> dict:
    """`count` pictures (a carousel's slides if not given) for a post about `topic`, in order: {"images", "said"},
    where `said` tells where they came from, in the worm's first person. `notes` steers the search and the pick
    (a video asks for black-and-white, dramatic pictures there). Raises ValueError if there are none at all."""
    download = download or pinterest.save_from_url
    slides = count or config["carousel"]["slides"]
    found: list[str] = []
    used = set(usage(store.list_posts()))
    if config["photos"]["auto_search"]:
        index = load_index()
        try:
            pins = finder.search(topic, notes, slides, config, avoid=used_pins(index, used))
        except pinterest.PinterestError as exc:
            worm.log(f"No pude buscar fotos en Pinterest ({str(exc)[:200]}): uso la biblioteca", kind="error")
            pins = []
        for pin in pins:
            try:
                name = _save_pin(pin, f"búsqueda: {topic}", index, download)[0]
            except (pinterest.PinterestError, ValueError):
                continue
            if name not in found and name not in used:  # a picture already posted never comes back from a search
                found.append(name)
        save_index(index)
        if len(found) >= slides:
            return {"images": found[:slides], "said": f"Busqué en Pinterest y bajé {len(found[:slides])} fotos"}

    library = [p.name for p in store.list_images() if p.name not in found]
    if not library:
        if found:
            return {"images": found, "said": f"Busqué en Pinterest y bajé {len(found)} fotos"}
        raise ValueError("No hay fotos en la biblioteca: agregá algunas en Imágenes")
    picked = writer.pick_photos(config, topic, notes, library, used=used,
                                descriptions=descriptions(library), count=slides)
    if not found:
        return {"images": picked, "said": f"Elegí {len(picked)} fotos de la biblioteca"}
    extra = picked[: slides - len(found)]
    return {"images": found + extra,
            "said": f"Bajé {len(found)} fotos de Pinterest y completé con {len(extra)} de la biblioteca"}


# ---------- by hand (the Fotos screen) ----------

def add_links(links: list[str], download: Download | None = None) -> list[dict]:
    """Saves the pictures of pasted Pinterest links: [{"link", "name"} or {"link", "error"}], one per link."""
    download = download or pinterest.save_from_url
    index = load_index()
    results = []
    for link in dict.fromkeys(l.strip() for l in links if l.strip()):
        try:
            name = _save_pin({"pin_url": link, "image_url": "", "description": ""}, "link", index, download)[0]
            results.append({"link": link, "name": name})
        except (pinterest.PinterestError, ValueError) as exc:
            results.append({"link": link, "error": str(exc)})
    save_index(index)
    return results


def forget(name: str) -> None:
    """Drops a deleted picture from the index."""
    index = load_index()
    if index["photos"].pop(name, None) is not None:
        save_index(index)


def boards_status(config: dict) -> list[dict]:
    synced = load_index()["boards"]
    return [{"url": b, "last_sync": synced.get(b, {}).get("last_sync"), "last_try": synced.get(b, {}).get("last_try")}
            for b in config["photos"]["boards"]]


def sync_soon(boards: list[str]) -> None:
    """Forgets when these boards were last read, so the worm reads them on its next pass."""
    index = load_index()
    for board in boards:
        index["boards"].pop(board, None)
    save_index(index)
