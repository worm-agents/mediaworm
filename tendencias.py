"""Hunting trends: every few days the worm looks on TikTok for videos that hit in its niche and learns new formatos
from them, so what it posts doesn't stay in the two formatos it came with.

    hunt(config)  one hunt (the pass runs it when due(); the app can ask for one)

A hunt goes:
1. the scout (Claude in your Chrome) searches TikTok: your `trends.watch` searches and @accounts, or searches it
   picks from the niche, and lists the videos that do well (it prefers ones without a person talking to camera:
   we make text, pictures and motion, not filmed people);
2. yt-dlp reads each new one's real numbers (views, date, length, sound) and keeps those over `trends.min_views`,
   within `trends.period`;
3. for the best ones, in order, until one works: the video is downloaded (one that can't be, like a photo post,
   is skipped: Claude only designs from what it saw), a few frames and its audio are taken,
   and Claude (`models.designer`) looks at the frames and either says it can't be made with what we have, or
   designs a formato: what content it needs (a JSON schema) and a plantilla that draws it (render_formato.py);
4. the plantilla is tried with an example, Claude looks at the result next to the original and fixes it once if
   it has to, and the formato goes into rotation with the original's sound (if `trends.copy_sound`).

data/tendencias.json remembers every video seen (so none is studied twice) and when the last hunt was.
The scout and yt-dlp go behind seams (Scout, Fetcher) with fakes for tests.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

import formatos
import llm
import render_formato
import settings
import store
import worm
from render import RenderError, data_uri

STATE = store.DATA / "tendencias.json"
REFERENCES = store.DATA / "referencias"
# A hunt that failed is tried again after this long, not on every pass.
RETRY_EVERY = timedelta(hours=6)
# With this many learned formatos still unused, there's no point learning more yet.
MAX_UNUSED = 3
# yt-dlp reads at most this many new videos per hunt, and at most this many are studied to learn one.
CHECK = 10
TRY = 3
# Longer videos aren't the short formats we make.
MAX_REFERENCE_SECONDS = 90
FRAMES = 10


class TrendError(RuntimeError):
    """TikTok couldn't be searched at all; the message says why, in Spanish."""


class NotReplicable(ValueError):
    """Claude looked at the video and it can't be made with what we have (a person talking, filmed footage…)."""


# ---------- state ----------

def load_state() -> dict:
    """{"last_hunt", "last_try", "seen": {video id: {url, views, …, "verdict", "formato"}}}."""
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        state = {}
    state.setdefault("seen", {})
    return state


def save_state(state: dict) -> None:
    store.write_json(STATE, state)


def video_id(url: str) -> str | None:
    found = re.search(r"/(?:video|photo)/(\d+)", url or "")
    return found.group(1) if found else None


def due(config: dict, now: datetime | None = None) -> bool:
    """Whether the pass should hunt now: it's on, the last hunt is older than `trends.every_days`, a failed one
    was not just tried, and there aren't MAX_UNUSED learned formatos still waiting to be used."""
    trends = config["trends"]
    if not trends["enabled"]:
        return False
    now = now or datetime.now()
    state = load_state()
    if _within(state.get("last_hunt"), now, timedelta(days=trends["every_days"])):
        return False
    if _within(state.get("last_try"), now, RETRY_EVERY):
        return False
    used = formatos.uses(store.list_posts())
    waiting = [f for f in formatos.load_all() if not f.get("builtin") and f.get("active") and not used.get(f["id"])]
    return len(waiting) < MAX_UNUSED


def _within(when: str | None, now: datetime, span: timedelta) -> bool:
    return bool(when) and datetime.fromisoformat(when).replace(tzinfo=None) > now - span


# ---------- the scout: finding videos on TikTok ----------

SCOUT_SCHEMA = {
    "type": "object",
    "properties": {
        "videos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "https://www.tiktok.com/@cuenta/video/<número> (o /photo/)"},
                    "author": {"type": "string"},
                    "shown": {"type": "integer", "description": "el número que muestra TikTok en el resultado"},
                    "date": {"type": "string", "description": "la fecha como aparece"},
                    "description": {"type": "string", "description": "la descripción del video, hasta 150 caracteres"},
                    "look": {"type": "string",
                             "description": "cómo se ve, por la portada: texto sobre fondo, fotos, persona hablando…"},
                    "faceless": {"type": "boolean", "description": "true si no es una persona hablando a cámara"},
                    "search": {"type": "string", "description": "la búsqueda o cuenta donde lo encontraste"},
                },
                "required": ["url", "author", "shown", "date", "description", "look", "faceless", "search"],
            },
        },
        "message": {"type": "string", "description": "qué pasó, en una o dos frases en español"},
    },
    "required": ["videos", "message"],
}

SAFETY = """Reglas:
- Trabajá solo en pestañas que abras vos; cerralas al terminar. No toques otras pestañas.
- Solo mirá: no des me gusta, no sigas, no comentes, no guardes, no compartas, no cambies nada de la cuenta.
- Si aparece un captcha, un pedido de inicio de sesión o algo que no esperabas, pará y contalo en el mensaje."""

PERIOD_WORDS = {"semana": "de la última semana", "mes": "del último mes", "3meses": "de los últimos 3 meses",
                "6meses": "de los últimos 6 meses", "todo": "de cualquier fecha"}


def scout_prompt(config: dict, avoid: list[str] = ()) -> str:
    account, trends = config["account"], config["trends"]
    lines = ["Buscá en TikTok videos que estén pegando en el nicho de esta cuenta, para inspirarnos en su formato."]
    lines.append(f"Nicho de la cuenta: {account.get('niche') or 'general'}")
    if account.get("context"):
        lines.append(f"De qué va: {account['context']}")
    brand = config["carousel"]["closing"]
    if brand.get("enabled") and brand.get("brand"):
        lines.append(f"La cuenta promociona {brand['brand']} ({brand.get('link', '')}): también sirven videos de apps "
                     "parecidas o de su competencia.")
    if trends["watch"]:
        lines.append("Mirá estas búsquedas y cuentas (una @cuenta es un perfil: abrilo y mirá sus videos más vistos):")
        lines += [f"- {w}" for w in trends["watch"]]
    else:
        lines.append("Elegí vos 3 búsquedas cortas y distintas que cubran el nicho (por ejemplo un tema central, "
                     "un hábito o una app parecida).")
    lines += [
        "Para una búsqueda abrí una pestaña en https://www.tiktok.com/search/video?q=<búsqueda>. Cada resultado es un "
        "elemento [data-e2e=\"search_video-item\"] y su texto trae un número, la descripción, la cuenta y la fecha: "
        "podés leerlos todos juntos con javascript_tool en vez de uno por uno.",
        f"Preferí videos {PERIOD_WORDS[trends['period']]} con números altos.",
        "Preferí formatos que se puedan hacer sin filmar a nadie: texto sobre fondo o sobre fotos, frases, listas, "
        "slideshows, edits con fotos, ilustraciones o animaciones, capturas de una app. Una persona hablando a cámara "
        "no nos sirve (marcalo faceless=false si igual lo anotás).",
        "Anotá hasta 15 videos, los mejores primero. No hace falta abrir cada video.",
    ]
    if avoid:
        lines.append("Estos ya los vimos, no los anotes: " + ", ".join(list(avoid)[-60:]))
    lines += ["", SAFETY]
    return "\n".join(lines)


class Scout(Protocol):
    def find(self, config: dict, avoid: list[str] = ()) -> list[dict]: ...


class ClaudeInChromeScout:
    """TikTok's search, read by Claude in your Chrome. Takes a few minutes."""

    def find(self, config: dict, avoid: list[str] = ()) -> list[dict]:
        try:
            result = llm.browse(scout_prompt(config, avoid), SCOUT_SCHEMA, model=config["models"]["browser"],
                                timeout=900)
        except llm.LLMError as exc:
            raise TrendError(str(exc)) from exc
        videos = [v for v in result["videos"] if video_id(v.get("url", ""))]
        if not videos:
            raise TrendError(result.get("message") or "No encontré videos en TikTok.")
        return videos


class FakeScout:
    """Scripted results for tests: each find() takes the next one (a list of videos or an exception)."""

    def __init__(self, results: list | None = None):
        self._results = list(results or [])
        self.calls = 0

    def find(self, config: dict, avoid: list[str] = ()) -> list[dict]:
        self.calls += 1
        result = self._results.pop(0) if self._results else []
        if isinstance(result, BaseException):
            raise result
        return [v for v in result if video_id(v["url"]) not in set(avoid)]


SCOUT = ClaudeInChromeScout()


# ---------- yt-dlp: the real numbers, the video, its frames and its audio ----------

class Fetcher(Protocol):
    def info(self, url: str) -> dict:
        """{"views", "likes", "date" (YYYY-MM-DD), "duration", "track", "artist", "author"}; raises on failure."""

    def prepare(self, url: str, folder: Path) -> dict:
        """Downloads the video to `folder`: {"frames": [paths], "audio": path or None}; raises on failure."""


class YtDlp:
    """TikTok sometimes answers yt-dlp with an «unexpected response» that works a few seconds later: every call
    is tried ATTEMPTS times, PAUSE seconds apart."""

    ATTEMPTS = 3
    PAUSE = 4.0

    def _ydl(self, **options):
        import yt_dlp
        return yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noprogress": True, "extractor_retries": 2,
                                 **options})

    def _extract(self, url: str, download: bool, **options) -> tuple[dict, Path | None]:
        import time
        for attempt in range(self.ATTEMPTS):
            try:
                with self._ydl(**options) as ydl:
                    data = ydl.extract_info(url, download=download)
                    return data, Path(ydl.prepare_filename(data)) if download else None
            except Exception:  # noqa: BLE001 - yt-dlp's DownloadError and friends
                if attempt == self.ATTEMPTS - 1:
                    raise
                time.sleep(self.PAUSE * (attempt + 1))
        raise AssertionError("unreachable")

    def info(self, url: str) -> dict:
        data, _ = self._extract(url, False, skip_download=True)
        day = data.get("upload_date") or ""
        return {"views": data.get("view_count"), "likes": data.get("like_count"),
                "date": f"{day[:4]}-{day[4:6]}-{day[6:]}" if len(day) == 8 else None,
                "duration": data.get("duration"), "track": data.get("track") or "", "artist": data.get("artist") or "",
                "author": data.get("uploader") or ""}

    def prepare(self, url: str, folder: Path) -> dict:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RenderError("Hace falta ffmpeg (winget install Gyan.FFmpeg)")
        folder.mkdir(parents=True, exist_ok=True)
        data, video = self._extract(url, True, format="b[ext=mp4]/b", outtmpl=str(folder / "referencia.%(ext)s"))
        seconds = float(data.get("duration") or 10)
        frames = folder / "cuadros"
        shutil.rmtree(frames, ignore_errors=True)
        frames.mkdir()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run([ffmpeg, "-v", "error", "-i", str(video), "-vf", f"fps={FRAMES / seconds:.4f},scale=540:-2",
                        "-frames:v", str(FRAMES), str(frames / "%02d.jpg")], check=True, capture_output=True,
                       creationflags=flags)
        audio = folder / "audio.m4a"
        done = subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(video), "-vn", "-c:a", "aac", "-b:a", "192k",
                               str(audio)], capture_output=True, creationflags=flags)
        video.unlink(missing_ok=True)  # the frames and the audio are all we keep
        return {"frames": sorted(frames.glob("*.jpg")), "audio": audio if done.returncode == 0 else None}


FETCHER = YtDlp()


class FakeFetcher:
    """For tests: `infos` maps a video id to its info (or an exception); prepare() writes nothing and returns
    `prepared` (or raises it)."""

    def __init__(self, infos: dict | None = None, prepared: dict | BaseException | None = None):
        self.infos = dict(infos or {})
        self.prepared = prepared if prepared is not None else {"frames": [], "audio": None}
        self.read: list[str] = []

    def info(self, url: str) -> dict:
        self.read.append(video_id(url))
        found = self.infos.get(video_id(url))
        if found is None or isinstance(found, BaseException):
            raise found or RuntimeError("sin datos")
        return found

    def prepare(self, url: str, folder: Path) -> dict:
        if isinstance(self.prepared, BaseException):
            raise self.prepared
        return self.prepared


# ---------- choosing which videos to study ----------

def worth_studying(ref: dict, config: dict, now: datetime) -> bool:
    """Over the views asked for, within the period, short enough, and not a person talking to camera."""
    trends = config["trends"]
    if ref.get("faceless") is False:
        return False
    if (ref.get("views") or 0) < trends["min_views"]:
        return False
    if ref.get("duration") and ref["duration"] > MAX_REFERENCE_SECONDS:
        return False
    days = settings.PERIODS[trends["period"]]
    if days and ref.get("date"):
        if datetime.fromisoformat(ref["date"]) < now - timedelta(days=days):
            return False
    return True


def _check(videos: list[dict], fetcher: Fetcher, seen: dict) -> list[dict]:
    """The new videos with their real numbers when yt-dlp can read them (the number TikTok shows otherwise)."""
    refs = []
    for video in sorted(videos, key=lambda v: v.get("shown") or 0, reverse=True)[:CHECK]:
        vid = video_id(video["url"])
        if not vid or vid in seen or video.get("faceless") is False:  # a person talking: not even worth reading
            continue
        ref = {"id": vid, "url": video["url"].split("?")[0], "author": video.get("author", ""),
               "description": video.get("description", ""), "look": video.get("look", ""),
               "faceless": video.get("faceless"), "search": video.get("search", ""), "views": video.get("shown"),
               "date": None, "duration": None, "track": "", "artist": ""}
        try:
            info = fetcher.info(ref["url"])
            ref.update({k: v for k, v in info.items() if v not in (None, "")})
        except Exception:  # noqa: BLE001 - yt-dlp can't read photos and some videos: keep what TikTok showed
            pass
        refs.append(ref)
    return refs


# ---------- learning a formato from a video ----------

DESIGN = f"""Sos el director creativo de una cuenta de TikTok. Mirás un video que está pegando en el nicho y diseñás
un formato propio inspirado en él, que un programa va a llenar con contenido nuevo cada vez.

Lo que podemos hacer: texto con cualquier tipografía de Google Fonts, fotos (las buscamos en Pinterest: estatuas,
guerreros, paisajes, ilustraciones, objetos, retratos de época…), formas, colores, SVG, y animarlo todo en el tiempo
(zoom, cortes al ritmo de la música, texto que aparece, transiciones). No podemos filmar a una persona hablando a
cámara ni conseguir el metraje filmado del original. Si el formato depende de eso, decí que no se puede.

La plantilla es una página HTML completa ({'/'.join(formatos.SIZES)} de tamaño, la que elijas: 9:16 es 1080×1920,
1:1 es 1080×1080, 4:5 es 1080×1350). Antes de que corran sus scripts existe window.DATA con:
- DATA.content: el contenido, con la forma del esquema que definas;
- DATA.images: las fotos (data URIs), en orden, tantas como images.count (pueden tener cualquier proporción:
  usá object-fit: cover o background-size: cover);
- DATA.brand y DATA.link: la marca y su link ("" si no hay): si la usás, que no se rompa cuando viene vacía;
- DATA.logo (data URI o ""), DATA.colors, DATA.fonts y DATA.wordmark: la marca (abajo te digo cómo es). Todo lo que
  es de la marca (el cierre, una firma) se hace con eso, nunca con una foto del post. Las tipografías de la marca ya
  están cargadas; podés sumar otras de Google Fonts para el resto si el estilo lo pide;
- en un video: DATA.duration (segundos) y DATA.beats = {{drop, hits: [[segundo, fuerza 0–1], …]}} de la música:
  usalos para que los cortes caigan en golpes fuertes (si no hay golpes, repartí parejo);
- en un carrusel: DATA.slides (cuántos).
Un video define window.seek(t) que dibuja el cuadro del segundo t; un carrusel define window.show(i) que dibuja
el slide i (desde 0). Tiene que ser determinista: nada de animaciones o transiciones CSS, setTimeout,
requestAnimationFrame, Math.random ni Date; todo se calcula desde t o i. Sin otros recursos de red que Google Fonts.
El texto nunca se corta ni se sale: achicalo hasta que entre. En 9:16 dejá libres los 480 px de abajo y los 150 px
de la derecha (ahí TikTok pone sus botones y la descripción) para el texto importante.

El esquema del contenido es un JSON Schema de un objeto: cada texto con maxLength, cada lista con minItems y
maxItems. Solo lo que cambia de un post a otro (la marca no va). Lo va a llenar otro Claude: poné description en
cada campo diciendo qué va ahí."""

DESIGN_SCHEMA = {
    "type": "object",
    "properties": {
        "replicable": {"type": "boolean"},
        "why": {"type": "string", "description": "por qué se puede o no hacer, en una frase"},
        "name": {"type": "string", "maxLength": 50, "description": "nombre corto del formato, en español"},
        "description": {"type": "string", "description": "cómo se ve y cómo se mueve, en dos o tres frases"},
        "idea": {"type": "string",
                 "description": "qué hace que el original pegue (el gancho, la estructura, el ángulo), para repetirlo"},
        "kind": {"type": "string", "enum": list(formatos.KINDS)},
        "size": {"type": "string", "enum": list(formatos.SIZES)},
        "duration": {"type": "number", "description": f"segundos de un video ({formatos.MIN_SECONDS}–{formatos.MAX_SECONDS})"},
        "slides": {"type": "integer", "description": f"slides de un carrusel (1–{formatos.MAX_SLIDES})"},
        "image_count": {"type": "integer", "description": f"cuántas fotos necesita (0–{formatos.MAX_IMAGES})"},
        "image_hint": {"type": "string", "description": "qué tipo de fotos buscar en Pinterest"},
        "content_schema": {"type": "string", "description": "el JSON Schema del contenido, como texto JSON"},
        "example_content": {"type": "string", "description": "un contenido de ejemplo para nuestra cuenta, como texto JSON"},
        "use_original_sound": {"type": "boolean", "description": "si conviene usar el audio del video original"},
        "template": {"type": "string", "description": "la página HTML completa"},
    },
    "required": ["replicable", "why", "name", "description", "idea", "kind", "size", "duration", "slides",
                 "image_count", "image_hint", "content_schema", "example_content", "use_original_sound", "template"],
}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean", "description": "true si se ve bien y se puede publicar así"},
        "problems": {"type": "string"},
        "template": {"type": "string", "description": "la plantilla corregida completa, o vacío si está bien"},
    },
    "required": ["ok", "problems", "template"],
}


def _reference_text(ref: dict) -> list[str]:
    lines = [f"Video original: {ref['url']} de @{ref.get('author') or '?'}"]
    numbers = [f"{ref['views']:,} vistas".replace(",", ".") if ref.get("views") else "",
               f"{ref['likes']:,} me gusta".replace(",", ".") if ref.get("likes") else "",
               f"{ref['duration']} s" if ref.get("duration") else "", ref.get("date") or ""]
    if any(numbers):
        lines.append("Datos: " + ", ".join(n for n in numbers if n))
    if ref.get("description"):
        lines.append(f"Descripción: {ref['description']}")
    if ref.get("look"):
        lines.append(f"Cómo se ve (visto en la búsqueda): {ref['look']}")
    if ref.get("track"):
        lines.append(f"Sonido: {ref['track']}" + (f" de {ref['artist']}" if ref.get("artist") else ""))
    return lines


def design_prompt(ref: dict, config: dict, frames: list[Path]) -> str:
    account = config["account"]
    lines = _reference_text(ref)
    if frames:
        lines.append("Cuadros del video, en orden (leé cada uno con Read antes de diseñar):")
        lines += [f"- {p}" for p in frames]
    else:
        lines.append("No pude bajar el video: diseñá con lo que dicen la descripción y cómo se ve.")
    lines += ["", f"Nuestra cuenta: {account.get('niche') or 'general'}"]
    if account.get("context"):
        lines.append(f"De qué va: {account['context']}")
    lines.append(f"Tono: {account.get('tone') or 'cercano'}. Idioma: "
                 f"{'español' if account.get('language', 'es') == 'es' else 'inglés'}.")
    import marca
    lines.append(marca.describe(config))
    lines.append("Diseñá un formato propio inspirado en este video (no una copia del contenido: su estructura y su "
                 "estilo, para nuestros temas), o decí que no se puede.")
    return "\n".join(lines)


def _parse_json(text: str, what: str) -> dict:
    try:
        value = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{what} no es JSON válido") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{what} tiene que ser un objeto")
    return value


def build_formato(design: dict, ref: dict, now: datetime | None = None) -> tuple[dict, str]:
    """The formato (without its sound yet) and its plantilla, from Claude's design. Raises NotReplicable if Claude
    said it can't be made, ValueError if the design doesn't hold together."""
    if not design.get("replicable"):
        raise NotReplicable(design.get("why") or "no se puede hacer con lo que tenemos")
    schema = _parse_json(design["content_schema"], "El esquema del contenido")
    if schema.get("type") != "object":
        raise ValueError("El esquema del contenido tiene que ser de un objeto")
    example = _parse_json(design["example_content"], "El contenido de ejemplo")
    template = design.get("template") or ""
    if "<" not in template:
        raise ValueError("La plantilla está vacía")
    kind = design["kind"] if design.get("kind") in formatos.KINDS else "video"
    name = (design.get("name") or "Formato nuevo").strip()[:50]
    formato = {
        "id": formatos.new_id(name, now), "name": name, "builtin": False, "kind": kind,
        "size": design["size"] if design.get("size") in formatos.SIZES else "9:16",
        "duration": max(formatos.MIN_SECONDS, min(formatos.MAX_SECONDS, float(design.get("duration") or 10))),
        "slides": max(1, min(formatos.MAX_SLIDES, int(design.get("slides") or 1))),
        "images": {"count": max(0, min(formatos.MAX_IMAGES, int(design.get("image_count") or 0))),
                   "hint": (design.get("image_hint") or "").strip()},
        "description": design.get("description", "").strip(), "idea": design.get("idea", "").strip(),
        "content_schema": schema, "example": example, "sound": None,
        "track": {"name": ref.get("track") or "", "artist": ref.get("artist") or ""},
        "use_original_sound": bool(design.get("use_original_sound")),
        "reference": {k: ref.get(k) for k in ("url", "author", "views", "likes", "date", "description", "duration")},
        "active": True, "retired": None, "created": store.now(),
    }
    return formato, template


def _test_images(count: int) -> list[str]:
    """Pictures for the test render: from the library (newest first), or plain gray ones if it's empty."""
    names = [p for p in store.list_images()][:count]
    images = [data_uri(p) for p in names]
    gray = ("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='1080' height='1350'>"
            "<rect width='100%' height='100%' fill='%23777'/></svg>")
    return images + [gray] * (count - len(images))


def _sound(formato: dict, ref: dict, audio: Path | None, config: dict) -> dict | None:
    """Measures the original's audio as the formato's own sound when it should be used; returns the sound to
    render with (None for a carousel)."""
    if formato["kind"] != "video":
        return None
    if audio and config["trends"]["copy_sound"] and formato["use_original_sound"]:
        import sonido
        name = f"tt-{ref['id']}"
        try:
            sonido.save(audio, name, store.SOUNDS)
            formato["sound"] = name
        except Exception as exc:  # noqa: BLE001 - without its own sound it uses the videos' one
            worm.log(f"No pude medir el audio del original ({str(exc)[:150]}): uso el sonido de los videos",
                     kind="error")
    return render_formato.sound_for(formato, config)


def learn(ref: dict, config: dict, fetcher: Fetcher = FETCHER) -> dict:
    """Studies one video and, if it can be made, saves a new formato in rotation. Returns the formato. Raises
    NotReplicable, or ValueError / RenderError / llm.LLMError when it couldn't be learned."""
    work = REFERENCES / ref["id"]
    worm.set_state("investigando", detail="bajando el video")
    try:
        media = fetcher.prepare(ref["url"], work)
    except Exception as exc:  # noqa: BLE001 - photo posts and some videos can't be downloaded
        raise NotReplicable(f"no pude bajarlo para mirarlo ({str(exc)[:120]})") from exc
    if not media.get("frames"):
        raise NotReplicable("no pude sacar cuadros del video para mirarlo")
    model = config["models"]["designer"]
    worm.set_state("investigando", detail="diseñando un formato")
    design = llm.ask(DESIGN, design_prompt(ref, config, media["frames"]), DESIGN_SCHEMA, model=model,
                     timeout=1200, files_dir=work.resolve())
    formato, template = build_formato(design, ref)
    sound = _sound(formato, ref, media.get("audio"), config)
    images = _test_images(formato["images"]["count"])
    trial = work / "prueba"

    def attempt(html: str) -> list[Path]:
        return _trial(formato, html, images, trial, sound, config)

    worm.set_state("investigando", detail="probando el formato")
    try:
        files = attempt(template)
    except RenderError as exc:  # one chance to fix it
        fixed = llm.ask(DESIGN, design_prompt(ref, config, media["frames"]) + "\n\nYa diseñaste esto y al probarlo "
                        f"falló: {exc}\nDevolvé la plantilla corregida (replicable=true y el resto igual).\n"
                        f"Plantilla:\n{template}", DESIGN_SCHEMA, model=model, timeout=1200,
                        files_dir=work.resolve())
        template = fixed.get("template") or template
        files = attempt(template)
    review = llm.ask(DESIGN, _review_prompt(formato, files, media["frames"], template), REVIEW_SCHEMA, model=model,
                     timeout=1200, files_dir=work.resolve())
    if not review["ok"] and "<" in (review.get("template") or ""):
        try:
            files = attempt(review["template"])
            template = review["template"]
        except RenderError:
            files = attempt(template)  # the fix broke it: keep the one that worked
    target = formatos.folder(formato["id"])
    target.mkdir(parents=True, exist_ok=True)
    formatos.template_path(formato["id"]).write_text(template, encoding="utf-8")
    shutil.rmtree(target / "prueba", ignore_errors=True)
    shutil.copytree(trial, target / "prueba")
    return formatos.save(formato)


def _trial(formato: dict, html: str, images: list[str], out_dir: Path, sound: dict | None, config: dict) -> list[Path]:
    import marca
    kit = marca.kit(config)
    return render_formato.stills(formato, html, formato["example"], images, out_dir, kit["name"], kit["link"], sound,
                                 kit)


def rebrand(formato_id: str, config: dict) -> dict:
    """Claude redoes a learned formato's plantilla so its brand parts follow the Marca as it is now, tries it and,
    if it works, keeps it (with new trial stills). Raises ValueError, RenderError or llm.LLMError."""
    import marca
    formato = formatos.get(formato_id)
    if formato is None or formato.get("builtin"):
        raise ValueError("Solo los formatos aprendidos tienen plantilla para cambiar")
    path = formatos.template_path(formato_id)
    work = formatos.folder(formato_id) / "rebrand"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    sound = render_formato.sound_for(formato, config) if formato["kind"] == "video" else None
    images = _test_images(formato["images"]["count"])
    old = formatos.preview_files(formato_id)
    prompt = "\n".join([
        f"Este es el formato «{formato['name']}»: {formato['description']}",
        "Así se ve hoy (leé las imágenes con Read):", *[f"- {p}" for p in old],
        marca.describe(config),
        "Cambiá la plantilla para que todo lo que es de la marca siga esa marca: el cierre con DATA.logo y "
        "DATA.wordmark, los colores y las tipografías de DATA, sin fotos del post como logo. Si la paleta del "
        "formato pega con la marca, usá el acento de la marca donde el formato tenía su acento. Lo demás (la "
        "estructura, el ritmo, el contenido) queda igual y con el mismo contrato. Devolvé ok=false, los cambios en "
        "problems y la plantilla completa en template.",
        "", "Plantilla:", path.read_text(encoding="utf-8")])
    answer = llm.ask(DESIGN, prompt, REVIEW_SCHEMA, model=config["models"]["designer"], timeout=1200,
                     files_dir=formatos.folder(formato_id).resolve())
    template = answer.get("template") or ""
    if "<" not in template:
        raise ValueError("Claude no devolvió una plantilla nueva")
    _trial(formato, template, images, work / "prueba", sound, config)
    path.write_text(template, encoding="utf-8")
    target = formatos.folder(formato_id) / "prueba"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(work / "prueba", target)
    shutil.rmtree(work, ignore_errors=True)
    formato["rebranded"] = store.now()
    return formatos.save(formato)


def _review_prompt(formato: dict, stills: list[Path], frames: list[Path], template: str) -> str:
    lines = [f"Probé el formato «{formato['name']}» ({formato['description']}) con el contenido de ejemplo.",
             "Así quedó (leé cada imagen con Read):", *[f"- {p}" for p in stills]]
    if frames:
        lines += ["El video original, para comparar:", *[f"- {p}" for p in frames]]
    lines += ["Fijate: ¿se lee todo, nada cortado ni encimado, nada tapado por los botones de TikTok? ¿Tiene la "
              "fuerza y el estilo del original? ¿Se ve profesional? Si está bien, ok=true y template vacío. Si no, "
              "ok=false, contá los problemas y devolvé la plantilla corregida completa (mismo contrato).",
              "", "Plantilla:", template]
    return "\n".join(lines)


# ---------- the hunt ----------

def hunt(config: dict, scout: Scout = SCOUT, fetcher: Fetcher = FETCHER, now: datetime | None = None) -> dict:
    """One hunt (see the module docstring): {"found", "studied", "formato": the learned one or None, "said"}.
    Raises TrendError if TikTok couldn't be searched."""
    now = now or datetime.now()
    state = load_state()
    state["last_try"] = now.isoformat(timespec="seconds")
    save_state(state)
    worm.set_state("investigando", detail="buscando en TikTok")
    videos = scout.find(config, avoid=list(state["seen"]))
    worm.set_state("investigando", detail="leyendo los números")
    refs = _check(videos, fetcher, state["seen"])
    for ref in refs:
        state["seen"][ref["id"]] = {**ref, "seen": store.now(), "verdict": None}
    save_state(state)
    candidates = sorted((r for r in refs if worth_studying(r, config, now)), key=lambda r: r.get("views") or 0,
                        reverse=True)
    learned, studied = None, 0
    for ref in candidates[:TRY]:
        studied += 1
        try:
            learned = learn(ref, config, fetcher)
            verdict = f"aprendido: {learned['name']}"
        except NotReplicable as exc:
            verdict = f"no se puede: {exc}"
        except Exception as exc:  # noqa: BLE001 - one bad video doesn't end the hunt
            verdict = f"falló: {str(exc)[:200]}"
            worm.log(f"No pude aprender un formato de {ref['url']}: {str(exc)[:200]}", kind="error")
        state = load_state()
        state["seen"].setdefault(ref["id"], ref).update(verdict=verdict, formato=learned and learned["id"])
        save_state(state)
        if learned:
            break
    state = load_state()
    state["last_hunt"] = now.isoformat(timespec="seconds")
    save_state(state)
    if learned:
        views = learned["reference"].get("views")
        said = (f"Aprendí un formato nuevo, «{learned['name']}», de un video de @{learned['reference']['author']}"
                + (f" con {views:,} vistas".replace(",", ".") if views else "") + ". Lo meto en la rotación.")
    elif candidates:
        said = f"Miré TikTok y estudié {studied} videos que pegan, pero ninguno se puede hacer con lo que tengo."
    else:
        said = f"Miré TikTok: {len(refs)} videos nuevos, ninguno con {config['trends']['min_views']:,} vistas o más " \
               "en el período.".replace(",", ".")
    return {"found": len(refs), "studied": studied, "formato": learned, "said": said}
