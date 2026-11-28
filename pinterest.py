"""Pinterest: saving pictures into the image library, and finding pins with Claude in Chrome.

save_from_url accepts pin links (pinterest.com/pin/…, pin.it/…) and direct image links (i.pinimg.com/…). From a
pin it takes the original-size picture. Pictures belong to their authors: the library is gitignored and never
published with the code.

Finding pins goes behind one seam, like TikTok Studio in tiktok.py:
    board_pins(board_url, config) -> [{"pin_url", "image_url", "description"}]
    search(topic, notes, count, config) -> [{"pin_url", "image_url", "description"}]
Both raise PinterestError when Pinterest can't be reached. ClaudeInChrome drives your Chrome; FakePinterest
replays scripted results for tests.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

import requests

import llm
import store

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/130.0 Safari/537.36",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
}
PINIMG = re.compile(r"https://i\.pinimg\.com/[^\"'\s\\]+?\.(?:jpe?g|png|webp)", re.IGNORECASE)
SIZE_SEGMENT = re.compile(r"(https://i\.pinimg\.com/)(?:\d+x\d*|originals)(/)")
MIN_BYTES = 15_000  # anything smaller is an avatar or thumbnail, not the pin


class PinterestError(RuntimeError):
    pass


def original_url(url: str) -> str:
    """i.pinimg.com/236x/… → i.pinimg.com/originals/… (the full-size file)."""
    return SIZE_SEGMENT.sub(r"\1originals\2", url)


def candidates_from_page(page_html: str) -> list[str]:
    """Image links in a pin page, best first: og:image, then the largest variants found in the page data."""
    found: list[str] = []
    og = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', page_html) or \
        re.search(r'<meta[^>]+content="([^"]+)"[^>]+property="og:image"', page_html)
    if og:
        found.append(og.group(1))
    for match in PINIMG.findall(page_html.replace("\\/", "/")):
        if "/originals/" in match or re.search(r"/(?:736x|564x|1200x)/", match):
            found.append(match)
    ordered: list[str] = []
    for url in found:
        for variant in (original_url(url), url):
            if variant not in ordered:
                ordered.append(variant)
    return ordered


def _download(url: str) -> bytes | None:
    try:
        response = requests.get(url, headers=HEADERS, timeout=30)
    except requests.RequestException:
        return None
    if response.status_code != 200 or not response.headers.get("content-type", "").startswith("image/"):
        return None
    return response.content if len(response.content) >= MIN_BYTES else None


def pin_id(url: str) -> str | None:
    """https://www.pinterest.com/pin/123/ → "123"; None for links without the number (pin.it, pinimg)."""
    found = re.search(r"/pin/(\d+)", url or "")
    return found.group(1) if found else None


def _name_for(url: str, prefix: str) -> str:
    ext = Path(urlparse(url).path).suffix.lower() or ".jpg"
    pin = re.search(r"/pin/(\d+)", prefix)
    stem = f"pin-{pin.group(1)}" if pin else "pin-" + Path(urlparse(url).path).stem[:12]
    return stem + ext


def save_from_url(url: str, pin_url: str = "") -> Path:
    """Downloads the picture behind a Pinterest link into the library and returns its path. For a direct image
    link, `pin_url` (the pin it came from) names the file after the pin."""
    url = url.strip()
    host = urlparse(url).netloc.lower()
    if not host:
        raise PinterestError("No es un link")
    if host.endswith("pinimg.com"):
        urls = [original_url(url), url]
        page_url = pin_url or url
    elif "pinterest." in host or host == "pin.it":
        try:
            response = requests.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
        except requests.RequestException as exc:
            raise PinterestError(f"No se pudo abrir el pin: {exc}") from exc
        if response.status_code != 200:
            raise PinterestError(f"Pinterest respondió {response.status_code}")
        page_url = response.url
        urls = candidates_from_page(response.text)
        if not urls:
            raise PinterestError("No encontré la imagen en ese pin (¿es un video o un pin privado?)")
    else:
        raise PinterestError("El link tiene que ser de Pinterest (pinterest.com, pin.it o i.pinimg.com)")
    for candidate in urls:
        data = _download(candidate)
        if data:
            return store.add_file(store.IMAGES, _name_for(candidate, page_url), data, store.IMAGE_EXTENSIONS)
    raise PinterestError("No pude descargar la imagen; guardala desde el navegador y subila a mano")


# ---------- finding pins with Claude in Chrome ----------

PINS_SCHEMA = {
    "type": "object",
    "properties": {
        "pins": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pin_url": {"type": "string", "description": "https://www.pinterest.com/pin/<número>/"},
                    "image_url": {"type": "string", "description": "link i.pinimg.com de la imagen, o vacío"},
                    "description": {"type": "string", "description": "qué muestra la foto, máximo 15 palabras"},
                },
                "required": ["pin_url", "image_url", "description"],
            },
        },
        "message": {"type": "string", "description": "qué pasó, en una o dos frases en español"},
    },
    "required": ["pins", "message"],
}

SAFETY = """Reglas:
- Trabajá solo en pestañas que abras vos; cerralas al terminar. No toques otras pestañas.
- Solo mirá: no guardes pines, no sigas a nadie, no comentes, no cambies nada de la cuenta.
- Para cada pin anotá su link (https://www.pinterest.com/pin/<número>/), el link de la imagen si lo ves
  (empieza con https://i.pinimg.com/) y qué muestra la foto, en español y en pocas palabras.
- Si aparece un captcha, un pedido de inicio de sesión o algo que no esperabas, pará y contalo en el mensaje."""

# The most pins read from a board in one sync.
BOARD_LIMIT = 50


def board_prompt(board_url: str, limit: int = BOARD_LIMIT) -> str:
    return "\n".join([
        f"Abrí una pestaña nueva en {board_url} (un tablero de Pinterest).",
        f"Bajá hasta ver {limit} pines o el final del tablero. Salteá videos y secciones; solo pines con foto.",
        "",
        SAFETY,
    ])


# How many already used pins the search prompt lists (the most recent ones); older ones are dropped afterwards.
AVOID_LISTED = 80


def search_prompt(topic: str, notes: str, count: int, avoid: list[str] = ()) -> str:
    lines = [f"Buscá en Pinterest fotos para un carrusel de TikTok sobre: {topic}"]
    if notes:
        lines.append(f"Enfoque: {notes}")
    lines += [
        "Abrí una pestaña nueva en https://www.pinterest.com/search/pins/?q=<búsqueda> con una búsqueda corta y "
        "concreta; si no aparece nada que sirva, probá otra (como mucho 3).",
        f"Elegí {count} fotos que encajen con el tema y entre sí: verticales (más altas que anchas), de buena calidad, "
        "sin texto encima ni marcas de agua. Nada de videos ni pines promocionados.",
    ]
    if avoid:
        lines += [
            "Estos pines ya los usé en otros carruseles: no los elijas. Si los primeros resultados son esos, bajá en "
            "la página o probá otra búsqueda (otro ángulo, otra palabra) hasta juntar fotos distintas:",
            ", ".join(list(avoid)[-AVOID_LISTED:]),
        ]
    lines += ["", SAFETY]
    return "\n".join(lines)


def clean_pins(pins: list[dict]) -> list[dict]:
    """Pins with a usable link, without repeats."""
    seen, out = set(), []
    for pin in pins:
        pin_url, image_url = str(pin.get("pin_url") or "").strip(), str(pin.get("image_url") or "").strip()
        key = pin_id(pin_url) or image_url or pin_url
        if not key or key in seen:
            continue
        seen.add(key)
        out.append({"pin_url": pin_url, "image_url": image_url, "description": str(pin.get("description") or "").strip()})
    return out


class Finder(Protocol):
    def board_pins(self, board_url: str, config: dict) -> list[dict]: ...

    def search(self, topic: str, notes: str, count: int, config: dict, avoid: list[str] = ()) -> list[dict]:
        """Up to `count` pins for the topic, none of the pin numbers in `avoid`."""


class ClaudeInChrome:
    """The real Pinterest, browsed by Claude in your Chrome. Each call takes a few minutes."""

    def _browse(self, prompt: str, config: dict) -> list[dict]:
        try:
            result = llm.browse(prompt, PINS_SCHEMA, model=config["models"]["browser"], timeout=600)
        except llm.LLMError as exc:
            raise PinterestError(str(exc)) from exc
        pins = clean_pins(result["pins"])
        if not pins:
            raise PinterestError(result.get("message") or "No encontré pines.")
        return pins

    def board_pins(self, board_url: str, config: dict) -> list[dict]:
        return self._browse(board_prompt(board_url), config)

    def search(self, topic: str, notes: str, count: int, config: dict, avoid: list[str] = ()) -> list[dict]:
        pins = self._browse(search_prompt(topic, notes, count, avoid), config)
        return [p for p in pins if pin_id(p["pin_url"]) not in set(avoid)][:count]


CHROME = ClaudeInChrome()


class FakePinterest:
    """In-memory Pinterest for tests. `boards` maps a board link to its pins (or to an exception, raised);
    `searches` is a script of results (a list of pins or an exception), one per search. Calls are recorded."""

    def __init__(self, boards: dict | None = None, searches: list | None = None):
        self.boards = dict(boards or {})
        self._searches = list(searches or [])
        self.board_reads: list[str] = []
        self.searched: list[str] = []
        self.avoided: list[list[str]] = []

    def board_pins(self, board_url: str, config: dict) -> list[dict]:
        self.board_reads.append(board_url)
        pins = self.boards.get(board_url, [])
        if isinstance(pins, BaseException):
            raise pins
        return clean_pins(pins)

    def search(self, topic: str, notes: str, count: int, config: dict, avoid: list[str] = ()) -> list[dict]:
        self.searched.append(topic)
        self.avoided.append(list(avoid))
        scripted = self._searches.pop(0) if self._searches else []
        if isinstance(scripted, BaseException):
            raise scripted
        return [p for p in clean_pins(scripted) if pin_id(p["pin_url"]) not in set(avoid)][:count]
