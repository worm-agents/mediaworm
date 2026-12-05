"""Claude writes the text of a post: a carousel (hook, slides, closing) or a video (typed hook and short lines over
pictures), plus the caption and hashtags.

Only prompts, schemas and turning Claude's answer into a deck; saving and rendering the post is create.py's job.
"""

from __future__ import annotations

import json

import llm
import settings
import video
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


# ---------- a video: typed hook, lines over pictures, closing ----------

VIDEO_SYSTEM = """Escribís videos cortos para TikTok, de unos 11 segundos, con cortes al ritmo de la música.
Primero un gancho que aparece palabra por palabra sobre fondo blanco; después frases cortas, cada una sobre una foto
en blanco y negro; al final la marca.
Lo que funciona:
- El gancho es una orden o una sentencia que frena el scroll ("Destruí tu zona de confort para crecer rápido.").
- Cada frase es una sentencia suelta, imperativa o rotunda, que se lee de un vistazo. No explica: golpea.
- Las frases tienen que ver con la foto que les toca y avanzan una idea, no repiten el gancho.
- Sin emojis ni hashtags en el video, sin signos de exclamación.
- La descripción invita a comentar (una pregunta corta funciona bien).
Estilos de frase: «limpio» (texto blanco arriba, sobre la foto), «resaltado» (texto marcado con resaltador, al centro),
«foco» (texto oscuro dentro de un círculo de luz). Variá: no uses el mismo en todas.
Respetá los límites de palabras: si una frase no entra, reescribila más corta."""

VIDEO_SCHEMA = {
    "type": "object",
    "properties": {
        "hook": {"type": "string", "maxLength": video.LIMITS["tipeado_chars"]},
        "phrases": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "maxLength": video.LIMITS["frase_chars"]},
                    "estilo": {"type": "string", "enum": list(video.STYLES)},
                },
                "required": ["text", "estilo"],
            },
        },
        "caption": {"type": "string", "maxLength": 600},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["hook", "phrases", "caption", "hashtags"],
}


def video_prompt(topic: str, config: dict, images: list[str], notes: str = "",
                 descriptions: dict[str, str] | None = None) -> str:
    account = config["account"]
    fixed = config["carousel"]["fixed_hashtags"]
    descriptions = descriptions or {}
    lines = [
        f"Tema del video: {topic}",
        f"Idioma: {'español' if account.get('language', 'es') == 'es' else 'inglés'}.",
    ]
    if account.get("niche"):
        lines.append(f"Nicho de la cuenta: {account['niche']}")
    if account.get("tone"):
        lines.append(f"Tono: {account['tone']}")
    if account.get("instructions"):
        lines.append(f"Instrucciones de la cuenta: {account['instructions']}")
    if notes:
        lines.append(f"Enfoque: {notes}")
    lines.append(f"Escribí {len(images)} frases, una por foto y en este orden:")
    lines += [f"{i + 1}. {name}" + (f": {descriptions[name]}" if descriptions.get(name) else "")
              for i, name in enumerate(images)]
    if fixed:
        lines.append(f"Estos hashtags se agregan solos, no los repitas: {' '.join(fixed)}")
    lines.append(f"Hashtags: como mucho {max(0, LIMITS['hashtags'] - len(fixed))}.")
    lines.append(f"Límites: gancho ≤ {video.LIMITS['tipeado_words']} palabras, "
                 f"cada frase ≤ {video.LIMITS['frase_words']} palabras.")
    return "\n".join(lines)


def _fit_words(text: str, limit: int) -> str:
    """Claude sometimes goes a word over: the extra words are cut rather than failing the whole video."""
    parts = text.split()
    return " ".join(parts[:limit]) if len(parts) > limit else text.strip()


def write_video(topic: str, config: dict, images: list[str], notes: str = "",
                descriptions: dict[str, str] | None = None) -> dict:
    """A video deck: the typed hook, one line over each of `images` (in order) and the closing, if it's on."""
    if not images:
        raise ValueError("Elegí al menos una imagen")
    images = images[: settings.MAX_PHRASES]
    prompt = video_prompt(topic, config, images, notes, descriptions)
    out = llm.ask(VIDEO_SYSTEM, prompt, VIDEO_SCHEMA, model=config["models"]["writer"])
    scenes = [{"type": "tipeado", "text": _fit_words(out["hook"], video.LIMITS["tipeado_words"])}]
    for image, phrase in zip(images, out["phrases"]):
        estilo = phrase.get("estilo") if phrase.get("estilo") in video.STYLES else "limpio"
        scenes.append({"type": "frase_imagen", "text": _fit_words(phrase["text"], video.LIMITS["frase_words"]),
                       "image": image, "estilo": estilo})
    if config["carousel"]["closing"]["enabled"] and config["carousel"]["closing"]["brand"]:
        scenes.append({"type": "cierre"})
    fixed = normalize_hashtags(config["carousel"]["fixed_hashtags"])
    hashtags = (fixed + [t for t in normalize_hashtags(out["hashtags"]) if t not in fixed])[: LIMITS["hashtags"]]
    return {"scenes": scenes, "caption": out["caption"].strip(), "hashtags": hashtags}


# ---------- a whole video on its own: first the topic, then the pictures for it ----------

STRATEGIST = "Sos el estratega de contenido de una cuenta de TikTok."

TOPIC_SCHEMA = {
    "type": "object",
    "properties": {
        "topic": {"type": "string", "maxLength": 90},
        "notes": {"type": "string", "description": "el enfoque o ángulo del post, en una o dos frases"},
    },
    "required": ["topic", "notes"],
}

PHOTOS_SCHEMA = {
    "type": "object",
    "properties": {"images": {"type": "array", "items": {"type": "string"}}},
    "required": ["images"],
}


def topic_prompt(config: dict, past_topics: list[str], formato: dict | None = None) -> str:
    account = config["account"]
    rumbo = config["worm"]["rumbo"]
    lines = [
        "Elegí el tema del próximo post de la cuenta (un carrusel o un video corto).",
        f"Nicho: {account.get('niche') or 'general'}",
    ]
    if formato and not formato.get("builtin"):
        reference = formato.get("reference") or {}
        lines.append(f"El post va a tener el formato «{formato['name']}»: {formato['description']}")
        lines.append(f"Viene de un video que pegó en TikTok ({reference.get('description') or 'sin descripción'}). "
                     f"Lo que lo hace funcionar: {formato['idea']}\nElegí un tema nuestro que aproveche esa idea.")
    if account.get("context"):
        lines.append(f"De qué va la cuenta: {account['context']}")
    lines.append(f"Tono: {account.get('tone') or 'cercano'}")
    if account.get("instructions"):
        lines.append(f"Instrucciones de la cuenta: {account['instructions']}")
    if rumbo:
        lines.append(f"Rumbo que pidió el dueño de la cuenta, lo más importante ahora: {rumbo}\n"
                     "El tema tiene que ir en esa dirección.")
    if past_topics:
        lines.append("Temas recientes o ya en la cola (no repitas ninguno ni su ángulo):\n"
                     + "\n".join(f"- {t}" for t in past_topics))
    lines.append("El tema tiene que poder frenar el scroll: concreto, con tensión o polémica, no genérico.")
    return "\n".join(lines)


def pick_topic(config: dict, past_topics: list[str], formato: dict | None = None) -> dict:
    """Claude picks a fresh topic for the account, steered by the Rumbo (and, for a learned formato, by what made
    its original video work). Returns {"topic", "notes"}."""
    idea = llm.ask(STRATEGIST, topic_prompt(config, past_topics, formato), TOPIC_SCHEMA,
                   model=config["models"]["writer"])
    return {"topic": idea["topic"].strip(), "notes": idea["notes"].strip()}


def photos_prompt(topic: str, notes: str, images: list[str], slides: int, used: set[str] = frozenset(),
                  descriptions: dict[str, str] | None = None) -> str:
    descriptions = descriptions or {}
    lines = [f"Tema del carrusel: {topic}"]
    if notes:
        lines.append(f"Enfoque: {notes}")
    listed = [f"- {name}" + (f": {descriptions[name]}" if descriptions.get(name) else "")
              + (" (ya usada)" if name in used else "") for name in images]
    lines += [
        "Fotos disponibles (el nombre del archivo o la descripción dice qué muestra):",
        *listed,
        f"Elegí {slides} fotos en orden (una por slide; repetí solo si no alcanzan). Usá solo nombres de la lista, "
        "y que las fotos tengan que ver con el tema (si el tema es de Séneca, fotos de Séneca).",
    ]
    if used & set(images):
        lines.append("Preferí las que no dicen «ya usada»; usá esas solo si no hay otras que encajen.")
    return "\n".join(lines)


def pick_photos(config: dict, topic: str, notes: str, images: list[str], used: set[str] = frozenset(),
                descriptions: dict[str, str] | None = None, count: int | None = None) -> list[str]:
    """Claude picks the pictures for `topic` from `images`, in slide order, preferring the ones not `used` yet.
    Pictures that aren't in `images` are dropped, and if none is left the first ones are used."""
    if not images:
        raise ValueError("No hay fotos en la biblioteca: agregá algunas en Imágenes")
    slides = count or config["carousel"]["slides"]
    prompt = photos_prompt(topic, notes, images, slides, used, descriptions)
    out = llm.ask(STRATEGIST, prompt, PHOTOS_SCHEMA, model=config["models"]["writer"])
    return [name for name in out["images"] if name in images] or images[:slides]


# ---------- a post of a learned formato: its content, shaped by the formato's schema ----------

FORMATO_SYSTEM = """Escribís el contenido de un post de TikTok que tiene un formato fijo: un programa lo dibuja con
lo que escribas, así que respetá la forma pedida y los límites de cada campo. Lo que funciona:
- El gancho frena el scroll: concreto, con tensión o curiosidad. Nada de "Hoy te voy a contar".
- Suena a una persona, no a una marca. Sin emojis salvo que el ejemplo los use.
- Cada texto se lee de un vistazo; si no entra, reescribilo más corto.
- La descripción invita a comentar (una pregunta corta funciona bien). Los hashtags mezclan el nicho con temas
  amplios; nunca más de los pedidos."""


def formato_schema(formato: dict) -> dict:
    return {"type": "object",
            "properties": {"content": formato["content_schema"], "caption": {"type": "string", "maxLength": 600},
                           "hashtags": {"type": "array", "items": {"type": "string"}}},
            "required": ["content", "caption", "hashtags"]}


def formato_prompt(topic: str, config: dict, formato: dict, images: list[str], notes: str = "",
                   descriptions: dict[str, str] | None = None) -> str:
    account = config["account"]
    fixed = config["carousel"]["fixed_hashtags"]
    descriptions = descriptions or {}
    lines = [f"Tema: {topic}",
             f"Formato «{formato['name']}»: {formato['description']}",
             f"Lo que hace funcionar al formato: {formato['idea']}",
             f"Idioma: {'español' if account.get('language', 'es') == 'es' else 'inglés'}."]
    if account.get("niche"):
        lines.append(f"Nicho de la cuenta: {account['niche']}")
    if account.get("tone"):
        lines.append(f"Tono: {account['tone']}")
    if account.get("instructions"):
        lines.append(f"Instrucciones de la cuenta: {account['instructions']}")
    if notes:
        lines.append(f"Enfoque: {notes}")
    if images:
        lines.append("Las fotos, en el orden en que salen:")
        lines += [f"{i + 1}. {name}" + (f": {descriptions[name]}" if descriptions.get(name) else "")
                  for i, name in enumerate(images)]
    lines.append("Un contenido de ejemplo (otro tema; copiá la forma, no el texto):")
    lines.append(json.dumps(formato["example"], ensure_ascii=False))
    if fixed:
        lines.append(f"Estos hashtags se agregan solos, no los repitas: {' '.join(fixed)}")
    lines.append(f"Hashtags: como mucho {max(0, LIMITS['hashtags'] - len(fixed))}.")
    return "\n".join(lines)


def write_formato(topic: str, config: dict, formato: dict, images: list[str], notes: str = "",
                  descriptions: dict[str, str] | None = None) -> dict:
    """The deck of a learned formato's post: {"content", "images", "caption", "hashtags"}."""
    prompt = formato_prompt(topic, config, formato, images, notes, descriptions)
    out = llm.ask(FORMATO_SYSTEM, prompt, formato_schema(formato), model=config["models"]["writer"])
    fixed = normalize_hashtags(config["carousel"]["fixed_hashtags"])
    hashtags = (fixed + [t for t in normalize_hashtags(out["hashtags"]) if t not in fixed])[: LIMITS["hashtags"]]
    return {"content": out["content"], "images": list(images), "caption": out["caption"].strip(),
            "hashtags": hashtags}
