"""Settings, normalized once: store.load_config passes every config through normalize() so the rest of the
code reads plain values (config["carousel"]["slides"], config["music"]["sounds"]…) without its own fallbacks.

What it fixes:
- the single `music.tiktok_sound` of older configs becomes the first entry of `music.sounds`;
- every sound has a name, an artist ("" if none) and `active`;
- `carousel.slides` is a whole number with room for one point between the hook and the closing, never over the maximum;
- choices the dashboard shows as lists (rotation, mode, positions…) fall back to the default if unknown;
- `music.seconds_per_slide` is a positive number.
"""

from __future__ import annotations

from deck import LIMITS

DEFAULT_SLIDES = 5
DEFAULT_SECONDS_PER_SLIDE = 3.0

# key path → (allowed values, default)
CHOICES = {
    ("account", "language"): (("es", "en"), "es"),
    ("carousel", "text_position"): (("top", "center", "bottom"), "bottom"),
    ("music", "mode"): (("tiktok", "mp3"), "tiktok"),
    ("music", "rotation"): (("order", "random", "fixed"), "order"),
    ("publishing", "visibility"): (("everyone", "self"), "everyone"),
}


def clamp_slides(value) -> int:
    """The configured slide count (5 if unset or unreadable), with room for at least one point, never over the maximum."""
    try:
        wanted = int(value or DEFAULT_SLIDES)
    except (TypeError, ValueError):
        wanted = DEFAULT_SLIDES
    return max(LIMITS["min_slides"] + 1, min(LIMITS["max_slides"], wanted))


def _sound(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    return {"name": name, "artist": str(raw.get("artist") or "").strip(), "active": bool(raw.get("active", True))}


def normalize(config: dict) -> dict:
    """Returns `config` (already merged with the defaults) with legacy and out-of-range values fixed, in place.
    Idempotent: normalizing a normalized config changes nothing, so saving it and loading it again round-trips."""
    music = config["music"]
    sounds = [s for s in map(_sound, music.get("sounds") or []) if s]
    legacy = str(music.pop("tiktok_sound", "") or "").strip()
    if not sounds and legacy:
        sounds = [{"name": legacy, "artist": "", "active": True}]
    music["sounds"] = sounds
    try:
        seconds = float(music.get("seconds_per_slide") or DEFAULT_SECONDS_PER_SLIDE)
    except (TypeError, ValueError):
        seconds = DEFAULT_SECONDS_PER_SLIDE
    music["seconds_per_slide"] = seconds if seconds > 0 else DEFAULT_SECONDS_PER_SLIDE
    music["mp3"] = music.get("mp3") or ""

    carousel = config["carousel"]
    carousel["slides"] = clamp_slides(carousel.get("slides"))
    carousel["fixed_hashtags"] = carousel.get("fixed_hashtags") or []

    for (section, key), (allowed, default) in CHOICES.items():
        if config[section].get(key) not in allowed:
            config[section][key] = default
    return config


def active_sounds(config: dict) -> list[dict]:
    """The TikTok sounds in use, in list order."""
    return [s for s in config["music"]["sounds"] if s.get("active", True)]
