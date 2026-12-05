"""TikTok Studio, behind one seam: upload a post and read the account's metrics.

The interface is two calls:
    upload(post, config, rehearsal=False) -> {"published", "url", "sound_added", "message"}
    read_metrics(config) -> {"rows", "message"}
Both raise TikTokError when TikTok Studio can't be reached at all (Chrome closed, Claude failed…).

Two adapters implement it: ClaudeInChrome drives your real Chrome through the claude CLI (the prompts and
schemas live here), and FakeStudio replays scripted results in memory and records its calls, for tests.
"""

from __future__ import annotations

from typing import Protocol

import llm
import settings
import store
from deck import caption_text

UPLOAD_URL = "https://www.tiktok.com/tiktokstudio/upload"
CONTENT_URL = "https://www.tiktok.com/tiktokstudio/content"

PUBLISH_SCHEMA = {
    "type": "object",
    "properties": {
        "published": {"type": "boolean", "description": "true solo si TikTok confirmó la publicación"},
        "post_url": {"type": "string", "description": "link de la publicación, o vacío si no lo encontraste"},
        "sound_added": {"type": "boolean"},
        "message": {"type": "string", "description": "qué pasó, en una o dos frases en español"},
    },
    "required": ["published", "post_url", "sound_added", "message"],
}

METRICS_SCHEMA = {
    "type": "object",
    "properties": {
        "account": {"type": "string"},
        "posts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "url": {"type": "string"},
                    "date": {"type": "string"},
                    "views": {"type": "integer"},
                    "likes": {"type": "integer"},
                    "comments": {"type": "integer"},
                    "shares": {"type": "integer"},
                },
                "required": ["description", "url", "date", "views", "likes", "comments", "shares"],
            },
        },
        "message": {"type": "string"},
    },
    "required": ["account", "posts", "message"],
}

SAFETY = """Reglas:
- Trabajá solo en pestañas que abras vos; cerralas al terminar. No toques otras pestañas.
- Antes de cerrar o salir de una pestaña de TikTok Studio con cambios, ejecutá con javascript_tool
  `window.confirm = () => true; window.onbeforeunload = null;` para que un diálogo nativo no la bloquee.
- No cambies nada de la cuenta, el perfil ni otras publicaciones. No sigas, no comentes, no mandes mensajes.
- Si aparece un captcha, un pedido de inicio de sesión o algo que no esperabas, pará y contalo en el mensaje."""


def publish_prompt(post: dict, config: dict, dry_run: bool = False) -> str:
    music = config["music"]
    pub = config["publishing"]
    handle = config["account"].get("tiktok_handle", "").lstrip("@")
    # A video post carries its own sound; a carousel goes up as a video only when the music is your own MP3.
    video_mode = bool(post.get("video")) and (store.post_format(post) == "video" or music["mode"] == "mp3")
    files = [str((store.ROOT / post["video"]).resolve())] if video_mode else \
        [str((store.ROOT / p).resolve()) for p in post["slides"]]
    caption = caption_text(post["deck"])
    steps = [
        f"Vas a publicar {'un video' if video_mode else f'un carrusel de {len(files)} fotos'} en TikTok desde TikTok Studio.",
        "",
    ]
    if (post.get("may_be_on_tiktok") or post.get("failed_attempts")) and not dry_run:
        # A previous run may have pressed Publicar before failing: never post the same thing twice.
        start = caption.strip().splitlines()[0][:60]
        steps += [
            f"0. Un intento anterior de publicar esto falló o se cortó. Antes de nada abrí {CONTENT_URL} y fijate si entre las "
            f"publicaciones más recientes hay una cuya descripción empiece con «{start}». Si está, NO publiques de nuevo: "
            "cerrá la pestaña, devolvé published=true con su link y contalo en el mensaje. Si no está, seguí.",
        ]
    steps += [
        f"1. Abrí una pestaña nueva en {UPLOAD_URL}{'' if video_mode else '?tab=photo'}"
        f"{'' if video_mode else ' (pestaña «Fotos»)'}.",
        "2. Comprobá que haya una sesión iniciada" + (f" y que la cuenta sea @{handle}" if handle else "")
        + ". Si no, no publiques.",
        "3. Subí estos archivos, en este orden, con la herramienta file_upload sobre el campo de archivo de la página:",
        *[f"   - {f}" for f in files],
        "4. Esperá a que termine de procesar. En la descripción, borrá lo que haya y escribí exactamente este texto "
        "(si al escribir un hashtag aparece una lista de sugerencias, cerrala con Escape o un espacio, sin elegir otra):",
        "<<<", caption, ">>>",
    ]
    if post.get("sound"):
        sound, artist = post["sound"], post.get("sound_artist") or ""
    else:  # no sound chosen yet (a rehearsal, an older post): the first one in use
        first = next(iter(settings.active_sounds(config)), None)
        sound, artist = (first["name"], first["artist"]) if first else (None, "")
    if not video_mode and sound:
        steps += [
            f"5. Agregá el sonido «{sound}»{f' de {artist}' if artist else ''}: buscá la opción de sonido o música "
            "del editor, buscalo por nombre y elegí el resultado que mejor coincida. "
            "Si no hay forma de agregar sonido desde la web o no aparece, NO publiques y explicalo en el mensaje.",
        ]
    else:
        steps.append("5. No agregues sonido." if not video_mode else "5. El video ya tiene la música; no agregues sonido.")
    steps.append(
        f"6. En «Quién puede ver esta publicación» elegí «{'Todos' if pub.get('visibility') == 'everyone' else 'Solo yo'}». "
        f"Comentarios: {'permitidos' if pub.get('allow_comments', True) else 'desactivados'}. "
        "Dejá el resto de las opciones como están.")
    if dry_run:
        steps.append(
            "7. ES UN ENSAYO: NO toques «Publicar» ni «Guardar borrador». Revisá que todo quedó bien (las fotos en orden, "
            "la descripción, el sonido) y después descartá la publicación así: primero ejecutá con javascript_tool "
            "`window.confirm = () => true; window.onbeforeunload = null; window.addEventListener('beforeunload', "
            "e => e.stopImmediatePropagation(), true);` (TikTok abre un diálogo nativo que bloquea la pestaña), "
            "después tocá «Descartar» y confirmá «Descartar cambios», y cerrá la pestaña. "
            "En el mensaje contá qué pasos funcionaron, cuáles no y por qué. "
            "Devolvé published=false.")
    else:
        steps += [
            "7. Tocá «Publicar» una sola vez y esperá la confirmación. Si no queda claro si se publicó, NO lo vuelvas a "
            f"tocar: fijate en {CONTENT_URL} si la publicación aparece.",
            f"8. Si podés, abrí {CONTENT_URL} y copiá el link de la publicación nueva (la más reciente).",
        ]
    steps += ["", SAFETY]
    return "\n".join(steps)



def metrics_prompt(config: dict, limit: int = 30) -> str:
    handle = config["account"].get("tiktok_handle", "").lstrip("@")
    return "\n".join([
        f"Abrí una pestaña nueva en {CONTENT_URL} (TikTok Studio → Publicaciones)"
        + (f" y comprobá que la cuenta sea @{handle}" if handle else "") + ".",
        f"Leé las {limit} publicaciones más recientes (bajá en la lista si hace falta). Para cada una anotá:",
        "el comienzo de la descripción (hasta 80 caracteres, tal cual), el link (https://www.tiktok.com/@…/video/… o /photo/…),",
        "la fecha, las visualizaciones, los me gusta, los comentarios y las veces compartida.",
        "Convertí números como «1,2 K» o «3.4M» a enteros (1200, 3400000). Si un dato no aparece, poné 0.",
        "Solo leé: no abras el editor ni cambies nada.",
        "",
        SAFETY,
    ])


class TikTokError(RuntimeError):
    """TikTok Studio couldn't be driven at all; the message says why, in Spanish."""


class Studio(Protocol):
    def upload(self, post: dict, config: dict, rehearsal: bool = False) -> dict: ...

    def read_metrics(self, config: dict) -> dict: ...


class ClaudeInChrome:
    """The real TikTok Studio, driven by Claude in your Chrome. Each call takes a few minutes."""

    def upload(self, post: dict, config: dict, rehearsal: bool = False) -> dict:
        """Uploads the post; with rehearsal=True does everything but pressing Publicar, then discards it."""
        try:
            result = llm.browse(publish_prompt(post, config, dry_run=rehearsal), PUBLISH_SCHEMA,
                                model=config["models"]["browser"], files_dir=store.post_dir(post["id"]).resolve())
        except llm.LLMError as exc:
            raise TikTokError(str(exc)) from exc
        return {"published": bool(result["published"]) and not rehearsal, "url": result["post_url"],
                "sound_added": bool(result["sound_added"]), "message": result["message"]}

    def read_metrics(self, config: dict) -> dict:
        """The most recent posts of the account, as rows {description, url, date, views, likes, comments, shares}."""
        try:
            result = llm.browse(metrics_prompt(config), METRICS_SCHEMA, model=config["models"]["browser"], timeout=600)
        except llm.LLMError as exc:
            raise TikTokError(str(exc)) from exc
        return {"rows": result["posts"], "message": result.get("message", "")}


CHROME = ClaudeInChrome()


class FakeStudio:
    """In-memory TikTok Studio for tests. Each call takes the next scripted result: a dict (merged over a
    successful default) or an exception, which is raised. With the script used up, uploads succeed and
    metrics read nothing. Calls are recorded in `uploads` (post id, rehearsal) and `metrics_reads`."""

    def __init__(self, uploads: list | None = None, metrics: list | None = None):
        self._uploads = list(uploads or [])
        self._metrics = list(metrics or [])
        self.uploads: list[tuple[str, bool]] = []
        self.metrics_reads = 0

    def upload(self, post: dict, config: dict, rehearsal: bool = False) -> dict:
        self.uploads.append((post["id"], rehearsal))
        scripted = self._uploads.pop(0) if self._uploads else {}
        if isinstance(scripted, BaseException):
            raise scripted
        result = {"published": not rehearsal, "url": "" if rehearsal else f"https://www.tiktok.com/@fake/photo/{len(self.uploads)}",
                  "sound_added": False, "message": "Ensayo" if rehearsal else "Publicado"}
        return result | scripted

    def read_metrics(self, config: dict) -> dict:
        self.metrics_reads += 1
        scripted = self._metrics.pop(0) if self._metrics else {}
        if isinstance(scripted, BaseException):
            raise scripted
        return {"rows": [], "message": ""} | scripted
