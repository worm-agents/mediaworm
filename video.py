"""Video posts: a list of scenes cut to the beat of a sound. Pure: no file system or browser access.

A video's deck is {"scenes": [...], "caption", "hashtags"}. Each scene has a type:

    tipeado       {"type": "tipeado", "text"}                      words appear one by one, on the music, on a plain background
    frase_imagen  {"type": "frase_imagen", "text", "image", "estilo"}  a short line over a black-and-white picture
    cierre        {"type": "cierre"}                               the brand, at the end

A sound is its audio plus where the music hits ({"duration", "drop", "typing", "hits"}, measured by sonido.py into
data/sonidos). plan() turns scenes and a sound into a timeline: the typed words land on the typing spots, the pictures
start on the drop, every cut lands on one of the strongest hits and the hits inside a picture make it punch.
"""

from __future__ import annotations

import re

from deck import HASHTAG, IMAGE_NAME, LIMITS as DECK_LIMITS, visible_text

SCENE_TYPES = ("tipeado", "frase_imagen", "cierre")
STYLES = ("limpio", "resaltado", "foco")

LIMITS = {
    "tipeado_words": 8,
    "tipeado_chars": 60,
    "frase_words": 7,
    "frase_chars": 50,
    "max_scenes": 7,
}

class TimelineError(ValueError):
    """The scenes don't fit in the sound."""


def words(text: str) -> list[str]:
    return visible_text(text or "").split()


def chunks(text: str) -> list[str]:
    """The pieces a typed text appears in, one per beat: one word each, short words (≤ 2 letters, like «de» or
    «tu») joined to the next one, so «zona de confort» goes «zona», «de confort»."""
    pieces: list[str] = []
    pending = ""
    for word in words(text):
        bare = re.sub(r"\W", "", word)
        if len(bare) <= 2 and not pending:
            pending = word
            continue
        pieces.append(f"{pending} {word}".strip())
        pending = ""
    if pending:
        if pieces:
            pieces[-1] += f" {pending}"
        else:
            pieces.append(pending)
    return pieces


def _check_line(errors: list[str], where: str, text, max_words: int, max_chars: int) -> None:
    if not isinstance(text, str) or not visible_text(text).strip():
        errors.append(f"{where}: falta el texto")
        return
    if len(words(text)) > max_words:
        errors.append(f"{where}: tiene {len(words(text))} palabras (máximo {max_words})")
    if len(visible_text(text).strip()) > max_chars:
        errors.append(f"{where}: tiene {len(visible_text(text).strip())} caracteres (máximo {max_chars})")


def validate_video(deck: dict, images: set[str] | None = None) -> list[str]:
    """The problems in Spanish; an empty list means the video can be rendered. `images`, if given, is the set of
    file names in the library."""
    if not isinstance(deck, dict):
        return ["el video tiene que ser un objeto"]
    scenes = deck.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        return ["faltan las escenas"]
    errors: list[str] = []
    if len(scenes) > LIMITS["max_scenes"]:
        errors.append(f"tiene {len(scenes)} escenas (máximo {LIMITS['max_scenes']})")
    if not any(isinstance(s, dict) and s.get("type") == "frase_imagen" for s in scenes):
        errors.append("tiene que haber al menos una frase sobre imagen")
    for index, scene in enumerate(scenes):
        where = f"Escena {index + 1}"
        if not isinstance(scene, dict) or scene.get("type") not in SCENE_TYPES:
            errors.append(f"{where}: el tipo tiene que ser {', '.join(SCENE_TYPES)}")
            continue
        kind = scene["type"]
        if kind == "cierre":
            if index != len(scenes) - 1:
                errors.append(f"{where}: el cierre va al final")
        elif kind == "tipeado":
            _check_line(errors, where, scene.get("text"), LIMITS["tipeado_words"], LIMITS["tipeado_chars"])
        else:
            _check_line(errors, where, scene.get("text"), LIMITS["frase_words"], LIMITS["frase_chars"])
            if scene.get("estilo", "limpio") not in STYLES:
                errors.append(f"{where}: el estilo tiene que ser {', '.join(STYLES)}")
            image = scene.get("image")
            if not isinstance(image, str) or not IMAGE_NAME.match(image):
                errors.append(f"{where}: elegí una imagen")
            elif images is not None and image not in images:
                errors.append(f"{where}: la imagen {image} ya no está en la biblioteca")

    caption = deck.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        errors.append("Descripción: falta el texto")
    elif len(caption) > DECK_LIMITS["caption"]:
        errors.append(f"Descripción: tiene {len(caption)} caracteres (máximo {DECK_LIMITS['caption']})")
    hashtags = deck.get("hashtags") or []
    if not isinstance(hashtags, list):
        errors.append("los hashtags tienen que ser una lista")
    else:
        if len(hashtags) > DECK_LIMITS["hashtags"]:
            errors.append(f"tiene {len(hashtags)} hashtags (máximo {DECK_LIMITS['hashtags']})")
        errors += [f"el hashtag {t!r} tiene que ser como #palabra" for t in hashtags
                   if not isinstance(t, str) or not HASHTAG.match(t)]
    return errors


# ---------- the timeline ----------

# Shortest a scene can last, in seconds.
MIN_SECONDS = {"frase_imagen": 1.2, "cierre": 0.6}
# Typed text after the drop: this much per chunk plus time to read it whole.
TYPED_CHUNK = 0.3
TYPED_READ = 0.8
# A typed text finishes at least this long before the drop, so it can be read whole.
TYPED_HOLD = 0.5
# Without a drop, the pictures start this long after the last typed chunk.
NO_DROP_HOLD = 1.0
# Cuts only go on hits at least this strong.
CUT_HIT = 0.45
# Hits this strong inside a picture scene make it punch (a quick zoom and flash), at least PUNCH_GAP apart.
PUNCH_HIT = 0.5
PUNCH_GAP = 0.35
PUNCH_MARGIN = (0.3, 0.25)  # not right after the scene starts nor right before it ends
# Choosing the cuts: the strength of the hits they land on, minus this much per second of unevenness.
UNEVEN_PENALTY = 0.3


def _min_seconds(scene: dict) -> float:
    if scene["type"] == "tipeado":
        return len(chunks(scene["text"])) * TYPED_CHUNK + TYPED_READ
    return MIN_SECONDS[scene["type"]]


def _best_cuts(scenes: list[dict], start: float, duration: float, hits: list[tuple[float, float]]) -> list[float]:
    """Where the scenes after `start` begin (the first one at `start`): on the strongest hits, every scene long
    enough, as even as it can be. Raises TimelineError if there's no way to fit them."""
    from itertools import combinations
    from statistics import pstdev

    if not scenes:
        return []
    candidates = [(t, s) for t, s in hits if start < t < duration and s >= CUT_HIT]
    best: tuple[float, list[float]] | None = None
    for cuts in combinations(candidates, len(scenes) - 1):
        starts = [start] + [t for t, _ in cuts]
        ends = starts[1:] + [duration]
        lengths = [e - b for b, e in zip(starts, ends)]
        if any(length < _min_seconds(scene) for length, scene in zip(lengths, scenes)):
            continue
        pictures = [length for length, scene in zip(lengths, scenes) if scene["type"] == "frase_imagen"]
        score = sum(s for _, s in cuts) - UNEVEN_PENALTY * (pstdev(pictures) if len(pictures) > 1 else 0)
        if best is None or score > best[0]:
            best = (score, starts)
    if best is None:
        raise TimelineError("No entran tantas escenas en el audio: sacá alguna o acortá el texto tipeado")
    return best[1]


def _punches(start: float, end: float, hits: list[tuple[float, float]]) -> list[float]:
    found: list[float] = []
    for t, s in hits:
        if s >= PUNCH_HIT and start + PUNCH_MARGIN[0] <= t <= end - PUNCH_MARGIN[1]:
            if not found or t - found[-1] >= PUNCH_GAP:
                found.append(t)
    return found


def plan(scenes: list[dict], sound: dict) -> list[dict]:
    """When each scene starts and ends, in seconds:
    [{**scene, "start", "end", "chunks": [(text, at), ...] (typed scenes), "golpes": [at, ...] (picture scenes)}].

    The opening typed scenes put one chunk on each typing spot of the sound and are read whole before the drop. The
    rest start on the drop and every cut lands on one of the strongest hits; hits inside a picture make it punch.
    The last scene ends with the sound. Raises TimelineError if they don't fit."""
    duration = float(sound["duration"])
    drop = sound.get("drop")
    typing = [t for t in sound.get("typing") or [] if 0 < t < duration]
    hits = [(float(t), float(s)) for t, s in sound.get("hits") or []]

    opening = 0
    while opening < len(scenes) and scenes[opening]["type"] == "tipeado":
        opening += 1
    timeline: list[dict] = []
    slots = [0.0] + typing  # where a typed chunk can appear
    cursor = 0
    for scene in scenes[:opening]:
        pieces = chunks(scene["text"])
        if cursor + len(pieces) > len(slots):
            raise TimelineError("El texto tipeado es demasiado largo para el audio: acortalo")
        times = slots[cursor:cursor + len(pieces)]
        if drop is not None and times[-1] > drop - TYPED_HOLD:
            raise TimelineError("El texto tipeado es demasiado largo para el audio: acortalo")
        timeline.append({**scene, "start": times[0], "chunks": list(zip(pieces, times))})
        cursor += len(pieces) + 1  # one spot to read it whole before the next one

    rest = scenes[opening:]
    if rest:
        if drop is not None and (not timeline or drop > timeline[-1]["chunks"][-1][1]):
            start = drop
        else:
            last = timeline[-1]["chunks"][-1][1] if timeline else 0.0
            start = next((t for t, s in hits if t >= last + NO_DROP_HOLD and s >= CUT_HIT), last + NO_DROP_HOLD)
        if not timeline:
            start = 0.0
        for scene, at in zip(rest, _best_cuts(rest, start, duration, hits)):
            timeline.append({**scene, "start": at})

    for index, item in enumerate(timeline):
        item["end"] = timeline[index + 1]["start"] if index + 1 < len(timeline) else duration
        if item["type"] == "frase_imagen":
            item["golpes"] = _punches(item["start"], item["end"], hits)
        elif item["type"] == "tipeado" and "chunks" not in item:
            # A typed text after the drop: its chunks spread over the first part of the scene.
            pieces = chunks(item["text"])
            step = (item["end"] - item["start"] - TYPED_READ) / max(1, len(pieces))
            item["chunks"] = [(piece, item["start"] + i * step) for i, piece in enumerate(pieces)]
    return timeline
