"""Settings, normalized once: store.load_config passes every config through normalize() so the rest of the
code reads plain values (config["carousel"]["slides"], config["music"]["sounds"]…) without its own fallbacks.

What it fixes:
- the single `music.tiktok_sound` of older configs becomes the first entry of `music.sounds`;
- every sound has a name, an artist ("" if none) and `active`;
- `carousel.slides` is a whole number with room for one point between the hook and the closing, never over the maximum;
- choices the app shows as lists (rotation, mode, positions…) fall back to the default if unknown;
- `music.seconds_per_slide` is a positive number;
- the old `automation` section becomes `worm` (`enabled: false` → `paused: true`); times are "HH:MM", sorted and
  unique, days are 0–6, `buffer` and `pass_every_minutes` are at least 1;
- the models are one of haiku, sonnet or opus; texts are stripped and the fixed hashtags are "#word";
- `models.claude_profile` is a stripped folder path ("" = the Claude account Windows gives the process);
- `photos.boards` is a list of distinct, non-empty links;
- `worm.video_mix` (the old Mezcla) is dropped: the formatos in rotation decide what the worm makes now;
- `brand` (the Marca, see marca.py): colors are "#rrggbb" (an unreadable one falls back to the default), fonts
  and the logo file name are stripped texts;
- `trends` (hunting viral videos on TikTok to learn formatos from): `every_days` > 0, `watch` a list of distinct
  searches or @accounts, `period` one of PERIODS, `min_views` and `max_uses` whole numbers;
- `video.phrases` (lines over a picture per video) is 1–4 and `video.sound` a stripped name.
"""

from __future__ import annotations

import re

from deck import LIMITS, normalize_hashtags

DEFAULT_SLIDES = 5
DEFAULT_SECONDS_PER_SLIDE = 3.0
DEFAULT_BUFFER = 3
DEFAULT_PASS_EVERY_MINUTES = 5
DEFAULT_METRICS_EVERY_HOURS = 12.0
DEFAULT_PHRASES = 3
MAX_PHRASES = 4

# key path → (allowed values, default)
CHOICES = {
    ("account", "language"): (("es", "en"), "es"),
    ("carousel", "text_position"): (("top", "center", "bottom"), "bottom"),
    ("music", "mode"): (("tiktok", "mp3"), "tiktok"),
    ("music", "rotation"): (("order", "random", "fixed"), "order"),
    ("publishing", "visibility"): (("everyone", "self"), "everyone"),
    ("models", "writer"): (("haiku", "sonnet", "opus"), "sonnet"),
    ("models", "browser"): (("haiku", "sonnet", "opus"), "sonnet"),
    ("models", "designer"): (("haiku", "sonnet", "opus"), "opus"),
    ("trends", "period"): (("semana", "mes", "3meses", "6meses", "todo"), "mes"),
}
# How far back a viral video may be, in days, for each `trends.period` (None: any age).
PERIODS = {"semana": 7, "mes": 31, "3meses": 92, "6meses": 183, "todo": None}
DEFAULT_TREND_DAYS = 2.0
DEFAULT_MIN_VIEWS = 100_000
DEFAULT_MAX_USES = 3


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
    carousel["fixed_hashtags"] = normalize_hashtags(carousel.get("fixed_hashtags") or [])
    closing = carousel["closing"]
    closing["enabled"] = bool(closing.get("enabled"))
    for key in ("brand", "link"):
        closing[key] = str(closing.get(key) or "").strip()
    account = config["account"]
    for key in ("tiktok_handle", "niche", "tone", "instructions"):
        account[key] = str(account.get(key) or "").strip()
    config["publishing"]["allow_comments"] = bool(config["publishing"].get("allow_comments"))

    for (section, key), (allowed, default) in CHOICES.items():
        if config[section].get(key) not in allowed:
            config[section][key] = default

    config["models"]["claude_profile"] = str(config["models"].get("claude_profile") or "").strip()
    config["account"]["context"] = str(config["account"].get("context") or "").strip()
    _normalize_worm(config)
    video = config["video"]
    video["sound"] = str(video.get("sound") or "").strip() or "coldnofu"
    video["phrases"] = min(MAX_PHRASES, _int_at_least(video.get("phrases"), 1, DEFAULT_PHRASES))
    photos = config["photos"]
    photos["auto_search"] = bool(photos.get("auto_search"))
    photos["boards"] = list(dict.fromkeys(b.strip() for b in photos.get("boards") or [] if isinstance(b, str) and b.strip()))
    _normalize_trends(config["trends"])
    _normalize_brand(config["brand"])
    return config


DEFAULT_COLORS = {"background": "#0b0b0b", "surface": "#1c1c1c", "text": "#f2f2f2", "muted": "#9a9a9a",
                  "accent": "#e8456b", "accent_light": "#ff8fa8"}
DEFAULT_FONTS = {"display": "Bebas Neue", "text": "Inter", "mono": "JetBrains Mono"}


def _hex(value, default: str) -> str:
    text = str(value or "").strip().lower()
    if re.fullmatch(r"#?[0-9a-f]{3}", text):
        text = "#" + "".join(ch * 2 for ch in text.lstrip("#"))
    if re.fullmatch(r"#?[0-9a-f]{6}", text):
        return "#" + text.lstrip("#")
    return default


def _normalize_brand(brand: dict) -> None:
    colors = brand.get("colors") if isinstance(brand.get("colors"), dict) else {}
    brand["colors"] = {k: _hex(colors.get(k), d) for k, d in DEFAULT_COLORS.items()}
    fonts = brand.get("fonts") if isinstance(brand.get("fonts"), dict) else {}
    brand["fonts"] = {k: str(fonts.get(k) or "").strip() or d for k, d in DEFAULT_FONTS.items()}
    for key in ("logo", "wordmark_accent", "guide"):
        brand[key] = str(brand.get(key) or "").strip()
    brand["logo"] = brand["logo"].replace("\\", "/").split("/")[-1]


def _normalize_trends(trends: dict) -> None:
    trends["enabled"] = bool(trends.get("enabled"))
    trends["copy_sound"] = bool(trends.get("copy_sound"))
    try:
        days = float(trends.get("every_days") or DEFAULT_TREND_DAYS)
    except (TypeError, ValueError):
        days = DEFAULT_TREND_DAYS
    trends["every_days"] = days if days > 0 else DEFAULT_TREND_DAYS
    watch = trends.get("watch") or []
    if isinstance(watch, str):
        watch = watch.splitlines()
    trends["watch"] = list(dict.fromkeys(w.strip() for w in watch if isinstance(w, str) and w.strip()))
    trends["min_views"] = _int_at_least(trends.get("min_views"), 0, DEFAULT_MIN_VIEWS)
    trends["max_uses"] = _int_at_least(trends.get("max_uses"), 1, DEFAULT_MAX_USES)


def _int_at_least(value, minimum: int, default: int) -> int:
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return default


def _hhmm(value) -> str | None:
    """'9:5' → '09:05'; None if it isn't a time of day."""
    try:
        hour, minute = (int(x) for x in str(value).split(":"))
    except (TypeError, ValueError):
        return None
    return f"{hour:02d}:{minute:02d}" if 0 <= hour < 24 and 0 <= minute < 60 else None


def _normalize_worm(config: dict) -> None:
    worm = config["worm"]
    # Older configs kept the schedule in `automation`, with `enabled` instead of `paused`. A saved config never
    # has both (saving writes `worm` and drops `automation`), so the old values win over the merged defaults.
    legacy = config.pop("automation", None)
    if isinstance(legacy, dict):
        worm["paused"] = not legacy.get("enabled", False)
        for key in ("times", "days", "metrics_every_hours"):
            if key in legacy:
                worm[key] = legacy[key]

    worm["paused"] = bool(worm.get("paused"))
    worm["times"] = sorted({t for t in map(_hhmm, worm.get("times") or []) if t})
    days = worm.get("days")
    worm["days"] = sorted({d for d in days if isinstance(d, int) and 0 <= d <= 6}) if isinstance(days, list) else list(range(7))
    worm["rumbo"] = str(worm.get("rumbo") or "").strip()
    worm["buffer"] = _int_at_least(worm.get("buffer"), 1, DEFAULT_BUFFER)
    worm.pop("video_mix", None)
    worm["pass_every_minutes"] = _int_at_least(worm.get("pass_every_minutes"), 1, DEFAULT_PASS_EVERY_MINUTES)
    try:
        hours = float(worm.get("metrics_every_hours") or 0)
    except (TypeError, ValueError):
        hours = DEFAULT_METRICS_EVERY_HOURS
    worm["metrics_every_hours"] = max(0.0, hours)


def active_sounds(config: dict) -> list[dict]:
    """The TikTok sounds in use, in list order."""
    return [s for s in config["music"]["sounds"] if s.get("active", True)]
