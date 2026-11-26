"""Claude writes the text of a carousel: hook, slides, closing, caption and hashtags.

Only prompts, schemas and turning Claude's answer into a deck; saving and rendering the post is create.py's job.
"""

from __future__ import annotations

import llm
from deck import LIMITS, normalize_hashtags

SYSTEM = """Escribís carruseles de fotos para TikTok (Photo Mode). Cada slide es una foto con texto encima.
Lo que funciona:
- El primer slide es el gancho: una frase que frena el scroll. Concreta, con tensión o curiosidad. Nada de "Hoy te voy a contar".
- Cada slide siguiente da UNA idea: un título corto y, si suma, un texto de una o dos frases.
- Suena a una persona, no a una marca. Sin emojis en los slides, sin signos de exclamación de más.
- Marcá con *asteriscos* una o dos palabras clave por slide para resaltarlas (no más).
- La descripción invita a comentar (una pregunta corta funciona bien).
- Los hashtags mezclan el nicho con temas amplios; nunca más de los pedidos.
Respetá los límites de caracteres: si una frase no entra, reescribila más corta."""

SCHEMA = {
    "type": "object",
    "properties": {
        "hook": {"type": "string", "maxLength": LIMITS["hook"]},
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "maxLength": LIMITS["title"]},
                    "body": {"type": "string", "maxLength": LIMITS["body"]},
                },
                "required": ["title", "body"],
            },
        },
        "closing": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "maxLength": LIMITS["title"]},
                "body": {"type": "string", "maxLength": LIMITS["body"]},
            },
            "required": ["title", "body"],
        },
        "caption": {"type": "string", "maxLength": 600},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["hook", "points", "closing", "caption", "hashtags"],
}


def build_prompt(topic: str, config: dict, slides: int, notes: str = "") -> str:
    account = config["account"]
    closing = config["carousel"]["closing"]
    fixed = config["carousel"]["fixed_hashtags"]
    lines = [
        f"Tema del carrusel: {topic}",
        f"Cantidad total de slides: {slides} (1 gancho, {slides - 2} de desarrollo y 1 de cierre).",
        f"Idioma: {'español' if account.get('language', 'es') == 'es' else 'inglés'}.",
    ]
    if account.get("niche"):
        lines.append(f"Nicho de la cuenta: {account['niche']}")
    if account.get("tone"):
        lines.append(f"Tono: {account['tone']}")
    if closing.get("enabled") and closing.get("brand"):
        lines.append(f"El cierre lleva a {closing['brand']} ({closing.get('link', '')}): mencionalo con naturalidad, sin sonar a anuncio.")
    else:
        lines.append("El cierre no promociona nada: es una conclusión o una pregunta que invite a guardar o comentar.")
    if fixed:
        lines.append(f"Estos hashtags se agregan solos, no los repitas: {' '.join(fixed)}")
    lines.append(f"Hashtags: como mucho {max(0, LIMITS['hashtags'] - len(fixed))}.")
    if account.get("instructions"):
        lines.append(f"Instrucciones de la cuenta: {account['instructions']}")
    if notes:
        lines.append(f"Pedido para este carrusel: {notes}")
    lines.append(f"Límites: gancho ≤ {LIMITS['hook']} caracteres, títulos ≤ {LIMITS['title']}, textos ≤ {LIMITS['body']}.")
    return "\n".join(lines)


def write_deck(topic: str, config: dict, images: list[str], notes: str = "") -> dict:
    """Returns a deck with one picture per slide, taken in order from `images` (repeating if there are fewer)."""
    if not images:
        raise ValueError("Elegí al menos una imagen")
    slides = config["carousel"]["slides"]
    out = llm.ask(SYSTEM, build_prompt(topic, config, slides, notes), SCHEMA, model=config["models"]["writer"])
    position = config["carousel"]["text_position"]
    deck_slides = [{"type": "hook", "text": out["hook"]}]
    deck_slides += [{"type": "point", "title": p["title"], "body": p.get("body", "")} for p in out["points"][: slides - 2]]
    deck_slides.append({"type": "cta", "title": out["closing"]["title"], "body": out["closing"].get("body", "")})
    for index, slide in enumerate(deck_slides):
        slide["image"] = images[index % len(images)]
        slide["position"] = position
    fixed = normalize_hashtags(config["carousel"]["fixed_hashtags"])
    hashtags = (fixed + [t for t in normalize_hashtags(out["hashtags"]) if t not in fixed])[: LIMITS["hashtags"]]
    return {"slides": deck_slides, "caption": out["caption"].strip(), "hashtags": hashtags}


# ---------- a whole video on its own: Claude picks the topic and the pictures ----------

IDEA_SCHEMA = {
    "type": "object",
    "properties": {
        "topic": {"type": "string", "maxLength": 90},
        "images": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "string", "description": "el enfoque o ángulo del carrusel, en una o dos frases"},
    },
    "required": ["topic", "images", "notes"],
}


def idea_prompt(config: dict, images: list[str], past_topics: list[str], slides: int) -> str:
    account = config["account"]
    lines = [
        "Elegí el tema del próximo carrusel de la cuenta y las fotos que van en cada slide.",
        f"Nicho: {account.get('niche') or 'general'}",
        f"Tono: {account.get('tone') or 'cercano'}",
        f"Fotos disponibles (el nombre del archivo describe la foto): {', '.join(images)}",
        f"Elegí {slides} fotos en orden (una por slide; repetí solo si no alcanzan). Usá solo nombres de la lista, "
        "y que las fotos tengan que ver con el tema (si el tema es de Séneca, fotos de Séneca).",
    ]
    if past_topics:
        lines.append("Temas ya usados (no repitas ninguno ni su ángulo):\n" + "\n".join(f"- {t}" for t in past_topics))
    if account.get("instructions"):
        lines.append(f"Instrucciones de la cuenta: {account['instructions']}")
    lines.append("El tema tiene que poder frenar el scroll: concreto, con tensión o polémica, no genérico.")
    return "\n".join(lines)


def pick_idea(config: dict, images: list[str], past_topics: list[str]) -> dict:
    """Claude picks a fresh topic and the pictures for it from `images`. Returns {"topic", "images", "notes"};
    pictures that aren't in the library are dropped, and if none is left the first ones of the library are used."""
    if not images:
        raise ValueError("No hay fotos en la biblioteca: agregá algunas en Imágenes")
    slides = config["carousel"]["slides"]
    idea = llm.ask("Sos el estratega de contenido de una cuenta de TikTok.", idea_prompt(config, images, past_topics, slides),
                   IDEA_SCHEMA, model=config["models"]["writer"])
    chosen = [name for name in idea["images"] if name in images] or images[:slides]
    return {"topic": idea["topic"], "images": chosen, "notes": idea["notes"]}
