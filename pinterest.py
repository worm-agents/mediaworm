"""Saves pictures from Pinterest into the image library.

Accepts pin links (pinterest.com/pin/…, pin.it/…) and direct image links (i.pinimg.com/…). From a pin it
takes the original-size picture. Pictures belong to their authors: the library is gitignored and never
published with the code.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

import requests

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


def _name_for(url: str, prefix: str) -> str:
    ext = Path(urlparse(url).path).suffix.lower() or ".jpg"
    pin = re.search(r"/pin/(\d+)", prefix)
    stem = f"pin-{pin.group(1)}" if pin else "pin-" + Path(urlparse(url).path).stem[:12]
    return stem + ext


def save_from_url(url: str) -> Path:
    """Downloads the picture behind a Pinterest link into the library and returns its path."""
    url = url.strip()
    host = urlparse(url).netloc.lower()
    if not host:
        raise PinterestError("No es un link")
    if host.endswith("pinimg.com"):
        urls = [original_url(url), url]
        page_url = url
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
