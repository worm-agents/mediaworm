"""The brand (Marca): the logo, colors, fonts and wordmark every formato uses for the parts that are the brand's,
like the closing, plus a short guide in words for Claude. Set in Ajustes → Marca (`config["brand"]`); the logo
file lives in data/marca/.

    kit(config)       what a plantilla gets: name, link, logo (data URI), colors, fonts, wordmark, guide
    describe(config)  the same in words, for the prompts that design formatos
    fonts_links(kit)  the Google Fonts stylesheets for the brand's fonts

The name and link come from the closing (`carousel.closing`): with the closing off, the posts don't promote
anything, so the kit has no name, link or logo, but still has its colors and fonts.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

import store

FOLDER = store.DATA / "marca"
COLORS = ("background", "surface", "text", "muted", "accent", "accent_light")
FONTS = ("display", "text", "mono")
COLOR_WORDS = {"background": "fondo", "surface": "superficies y tarjetas", "text": "texto", "muted": "texto secundario",
               "accent": "acento principal", "accent_light": "acento claro"}


def logo_path(config: dict) -> Path | None:
    name = config["brand"]["logo"]
    path = FOLDER / name if name else None
    return path if path and path.is_file() else None


def wordmark(name: str, accent: str) -> dict:
    """«lifeprime» with accent «prime» → {"plain": "life", "accent": "prime"}: the part to paint in the accent
    color, if the name ends with it."""
    if accent and name.lower().endswith(accent.lower()) and len(accent) < len(name):
        return {"plain": name[: -len(accent)], "accent": name[-len(accent):]}
    return {"plain": name, "accent": ""}


def kit(config: dict) -> dict:
    from render import data_uri

    brand, closing = config["brand"], config["carousel"]["closing"]
    on = closing["enabled"] and bool(closing["brand"])
    logo = logo_path(config) if on else None
    name = closing["brand"] if on else ""
    return {"name": name, "link": closing["link"] if on else "", "logo": data_uri(logo) if logo else "",
            "colors": dict(brand["colors"]), "fonts": dict(brand["fonts"]),
            "wordmark": wordmark(name, brand["wordmark_accent"]), "guide": brand["guide"]}


# Google Fonts refuses a whole request that asks a font for a weight it doesn't have: these come in one weight.
SINGLE_WEIGHT = {"Bebas Neue", "Anton", "Archivo Black", "Instrument Serif", "Abril Fatface", "Bungee",
                 "Black Ops One", "Alfa Slab One", "Permanent Marker"}


def fonts_links(kit_: dict) -> list[str]:
    """One Google Fonts stylesheet per brand font (so one unknown font doesn't break the others)."""
    links = []
    for family in dict.fromkeys(kit_["fonts"].values()):
        if family:
            weights = "" if family in SINGLE_WEIGHT else ":wght@400;600;700;800"
            links.append(f"https://fonts.googleapis.com/css2?family={quote_plus(family)}{weights}&display=swap")
    return links


def describe(config: dict) -> str:
    k = kit(config)
    lines = ["La marca (window.DATA trae todo esto; usalo, no lo escribas fijo en la plantilla):"]
    if k["name"]:
        mark = k["wordmark"]
        lines.append(f"- Nombre: {k['name']} (DATA.brand), link {k['link'] or '—'} (DATA.link). Wordmark: "
                     + (f"«{mark['plain']}» en color de texto y «{mark['accent']}» en el acento" if mark["accent"]
                        else "el nombre entero") + " (DATA.wordmark.plain y DATA.wordmark.accent).")
        lines.append("- Logo: DATA.logo, una imagen (data URI) del ícono de la app; mostralo en el cierre, nunca "
                     "uses una foto del post como logo." if k["logo"] else "- No hay logo: usá el wordmark.")
    else:
        lines.append("- Este post no promociona nada: no pongas marca, cierre de marca ni link.")
    lines.append("- Colores (DATA.colors): " + ", ".join(f"{COLOR_WORDS[c]} {k['colors'][c]} (.{c})" for c in COLORS))
    lines.append("- Tipografías (DATA.fonts, ya cargadas): " + ", ".join(f"{f} {k['fonts'][f]} (.{f})" for f in FONTS))
    if k["guide"]:
        lines.append(f"- Guía de la marca: {k['guide']}")
    return "\n".join(lines)
