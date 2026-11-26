"""Validation for photo carousels (TikTok Photo Mode). Pure: no file system or browser access.

A deck is the text of one post: a list of slides plus the caption. Each slide sits on a picture from
the image library (for example, saved from Pinterest).
"""

from __future__ import annotations

import re

LIMITS = {
    "min_slides": 2,
    "max_slides": 10,
    "hook": 90,
    "title": 70,
    "body": 180,
    "caption": 2200,
    "hashtags": 8,
}

SLIDE_TYPES = ("hook", "point", "cta")
POSITIONS = ("top", "center", "bottom")
HASHTAG = re.compile(r"^#[\w]+$", re.UNICODE)
IMAGE_NAME = re.compile(r"^[\w.-]+\.(?:png|jpe?g|webp)$", re.IGNORECASE)


def visible_text(text: str) -> str:
    """Text without the *highlight* markers, which is what the viewer reads."""
    return text.replace("*", "")


def highlight_segments(text: str) -> list[tuple[str, bool]]:
    """Splits 'plain *highlighted* plain' into (text, highlighted) parts; unmatched asterisks stay literal."""
    parts: list[tuple[str, bool]] = []
    last = 0
    for match in re.finditer(r"\*([^*]+)\*", text):
        if match.start() > last:
            parts.append((text[last:match.start()], False))
        parts.append((match.group(1), True))
        last = match.end()
    if last < len(text):
        parts.append((text[last:], False))
    return parts


def slide_text(slide: dict) -> str:
    """The main line of a slide: the hook's text or the title of any other slide."""
    return slide.get("text") if slide.get("type") == "hook" else slide.get("title")


def _check_text(errors: list[str], where: str, value, limit: int, required: bool) -> None:
    if value is None or value == "":
        if required:
            errors.append(f"{where}: falta el texto")
        return
    if not isinstance(value, str):
        errors.append(f"{where}: tiene que ser texto")
        return
    length = len(visible_text(value).strip())
    if required and length == 0:
        errors.append(f"{where}: falta el texto")
    if length > limit:
        errors.append(f"{where}: tiene {length} caracteres (máximo {limit})")


def validate_deck(deck: dict, images: set[str] | None = None) -> list[str]:
    """Returns the problems in Spanish; an empty list means the deck can be rendered.

    `images`, if given, is the set of file names in the library: slides must use one of them.
    """
    if not isinstance(deck, dict):
        return ["el carrusel tiene que ser un objeto"]
    errors: list[str] = []
    slides = deck.get("slides")
    if not isinstance(slides, list):
        return ["faltan los slides"]
    if not LIMITS["min_slides"] <= len(slides) <= LIMITS["max_slides"]:
        errors.append(f"tiene {len(slides)} slides (entre {LIMITS['min_slides']} y {LIMITS['max_slides']})")
    for index, slide in enumerate(slides):
        where = f"Slide {index + 1}"
        if not isinstance(slide, dict) or slide.get("type") not in SLIDE_TYPES:
            errors.append(f"{where}: el tipo tiene que ser hook, point o cta")
            continue
        kind = slide["type"]
        if index == 0 and kind != "hook":
            errors.append("Slide 1: tiene que ser el gancho (hook)")
        if index > 0 and kind == "hook":
            errors.append(f"{where}: solo el primer slide puede ser el gancho")
        if kind == "hook":
            _check_text(errors, where, slide.get("text"), LIMITS["hook"], True)
        else:
            _check_text(errors, f"{where} (título)", slide.get("title"), LIMITS["title"], True)
            _check_text(errors, f"{where} (texto)", slide.get("body"), LIMITS["body"], False)
        image = slide.get("image")
        if not isinstance(image, str) or not IMAGE_NAME.match(image):
            errors.append(f"{where}: elegí una imagen")
        elif images is not None and image not in images:
            errors.append(f"{where}: la imagen {image} ya no está en la biblioteca")
        if slide.get("position", "bottom") not in POSITIONS:
            errors.append(f"{where}: la posición del texto tiene que ser top, center o bottom")

    _check_text(errors, "Descripción", deck.get("caption"), LIMITS["caption"], True)
    hashtags = deck.get("hashtags") or []
    if not isinstance(hashtags, list):
        errors.append("los hashtags tienen que ser una lista")
    else:
        if len(hashtags) > LIMITS["hashtags"]:
            errors.append(f"tiene {len(hashtags)} hashtags (máximo {LIMITS['hashtags']})")
        for tag in hashtags:
            if not isinstance(tag, str) or not HASHTAG.match(tag):
                errors.append(f"el hashtag {tag!r} tiene que ser como #palabra")
        if isinstance(deck.get("caption"), str) and len(caption_text(deck)) > LIMITS["caption"]:
            errors.append(f"descripción más hashtags supera {LIMITS['caption']} caracteres")
    return errors


def normalize_hashtags(raw) -> list[str]:
    """Accepts '#a #b', 'a, b' or a list and returns ['#a', '#b'] without duplicates."""
    items = raw if isinstance(raw, list) else re.split(r"[\s,]+", str(raw or ""))
    tags: list[str] = []
    for item in items:
        word = str(item).strip().lstrip("#")
        if word and f"#{word}" not in tags:
            tags.append(f"#{word}")
    return tags


def caption_text(deck: dict) -> str:
    """What gets pasted into TikTok's description field."""
    caption = (deck.get("caption") or "").strip()
    tags = " ".join(deck.get("hashtags") or [])
    return f"{caption}\n\n{tags}" if tags else caption
