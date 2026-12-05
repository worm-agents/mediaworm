"""Renders a post made with a learned formato: its page (plantilla.html) filled with the post's content.

The contract of a plantilla (Claude writes it when it learns the formato; tendencias.DESIGN tells it this):

- It is a whole HTML page of the formato's size. Before its scripts run, `window.DATA` holds:
      content   the post's content, shaped by the formato's content schema
      images    the pictures, as data URIs, in order
      brand     the brand name ("" if the closing is off) and `link`
      logo, colors, fonts, wordmark: the Marca (see marca.py); the brand's fonts are already loaded
      video:    duration (seconds) and beats {"drop", "hits": [[seconds, strength 0–1], …]} of its sound
      carrusel: slides (how many)
- A video defines `window.seek(t)`, which draws the frame at second t; a carousel defines `window.show(i)`,
  which draws slide i (from 0). Both must be deterministic: no CSS animations or transitions, no timers, no
  Math.random or Date. Fonts may come from Google Fonts; nothing else from the network.

Like render_video.py, Playwright steps through the video at FPS and pipes each frame to ffmpeg with the sound.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import formatos
from deck import caption_text
from render import RenderError, data_uri

FPS = 30
# For a learned video: how many stills the app shows, spread over the video.
STILLS = 4


def page_html(template: str, data: dict) -> str:
    """The plantilla with `window.DATA` set before anything in it runs (and the brand's fonts loaded)."""
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    fonts = "".join(f'<link rel="stylesheet" href="{href}">' for href in data.get("font_links") or [])
    script = f"{fonts}<script>window.DATA = {payload};</script>"
    lowered = template.lower()
    at = lowered.find("<head>")
    if at >= 0:
        at += len("<head>")
        return template[:at] + script + template[at:]
    at = lowered.find("<html")
    if at >= 0:
        at = template.index(">", at) + 1
        return template[:at] + script + template[at:]
    return script + template


def _data(formato: dict, content: dict, images: list[str], brand: str, link: str, sound: dict | None,
          kit: dict | None = None) -> dict:
    import marca

    kit = kit or {"logo": "", "colors": {}, "fonts": {}, "wordmark": marca.wordmark(brand, "")}
    data = {"content": content, "images": images, "brand": brand, "link": link, "logo": kit["logo"],
            "colors": kit["colors"], "fonts": kit["fonts"], "wordmark": kit["wordmark"],
            "font_links": marca.fonts_links(kit) if kit["fonts"] else []}
    if formato["kind"] == "video":
        data["duration"] = duration(formato, sound)
        data["beats"] = {"drop": (sound or {}).get("drop"), "hits": (sound or {}).get("hits") or []}
    else:
        data["slides"] = formato.get("slides") or 1
    return data


def duration(formato: dict, sound: dict | None) -> float:
    """How long a video of this formato lasts: what it asks for, never longer than its own sound (a sound taken
    from the original video ends where it ends) and within MIN_SECONDS–MAX_SECONDS."""
    seconds = float(formato.get("duration") or 10)
    if sound and formato.get("sound") and sound.get("duration"):
        seconds = min(seconds, float(sound["duration"]))
    return round(max(formatos.MIN_SECONDS, min(formatos.MAX_SECONDS, seconds)), 3)


class _Page:
    """A Playwright page with the plantilla loaded, remembering the script errors it throws."""

    def __init__(self, pw, formato: dict, html: str):
        width, height = formatos.SIZES.get(formato.get("size"), formatos.SIZES["9:16"])
        self.browser = pw.chromium.launch()
        self.errors: list[str] = []
        self.page = self.browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        self.page.on("pageerror", lambda exc: self.errors.append(str(exc)[:300]))
        self.page.set_content(html, wait_until="load")
        self.page.evaluate("() => document.fonts.ready")
        needed = "seek" if formato["kind"] == "video" else "show"
        if not self.page.evaluate(f"() => typeof window.{needed} === 'function'"):
            self.fail(f"la plantilla no define window.{needed}")

    def draw(self, call: str, arg: float) -> None:
        try:
            self.page.evaluate(f"x => window.{call}(x)", arg)
        except Exception as exc:  # noqa: BLE001 - a script error inside the plantilla
            self.errors.append(str(exc)[:300])
        if self.errors:
            self.fail(self.errors[0])

    def fail(self, why: str) -> None:
        raise RenderError(f"La plantilla falló: {why}")

    def close(self) -> None:
        self.browser.close()


def stills(formato: dict, template: str, content: dict, images: list[str], out_dir: Path, brand: str = "",
           link: str = "", sound: dict | None = None, kit: dict | None = None) -> list[Path]:
    """The stills of a post: every slide of a carousel, or STILLS moments of a video, as out_dir/01.png…
    Raises RenderError if the plantilla throws, lacks its function, or draws the same thing every time."""
    from playwright.sync_api import sync_playwright

    data = _data(formato, content, images, brand, link, sound, kit)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    if formato["kind"] == "video":
        moments = [data["duration"] * (i + 0.5) / STILLS for i in range(STILLS)]
        call = "seek"
    else:
        moments, call = list(range(data["slides"])), "show"
    files: list[Path] = []
    with sync_playwright() as pw:
        page = _Page(pw, formato, page_html(template, data))
        try:
            for index, at in enumerate(moments):
                page.draw(call, at)
                target = out_dir / f"{index + 1:02d}.png"
                page.page.screenshot(path=str(target))
                files.append(target)
        finally:
            page.close()
    if len(files) > 1 and len({f.read_bytes() for f in files}) == 1:
        raise RenderError("La plantilla falló: dibuja lo mismo en todos los " +
                          ("momentos del video" if call == "seek" else "slides"))
    return files


def render_video(formato: dict, template: str, content: dict, images: list[str], sound: dict, target: Path,
                 brand: str = "", link: str = "", kit: dict | None = None) -> Path:
    """The whole video at FPS, with the sound (looped if it's shorter), to `target`."""
    from playwright.sync_api import sync_playwright

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RenderError("Para armar el video hace falta ffmpeg (winget install Gyan.FFmpeg)")
    data = _data(formato, content, images, brand, link, sound, kit)
    seconds = data["duration"]
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
           "-stream_loop", "-1", "-i", str(sound["path"]), "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
           "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
           "-af", f"afade=t=out:st={max(0, seconds - 0.4):.3f}:d=0.4", "-t", f"{seconds:.3f}",
           "-movflags", "+faststart", str(target)]
    with sync_playwright() as pw:
        page = _Page(pw, formato, page_html(template, data))
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                for frame in range(int(seconds * FPS) + 1):
                    page.draw("seek", frame / FPS)
                    proc.stdin.write(page.page.screenshot(type="jpeg", quality=92))
            finally:
                proc.stdin.close()
                error = proc.stderr.read().decode(errors="replace")
                proc.wait()
            if proc.returncode != 0:
                raise RenderError(f"ffmpeg falló: {error.strip()[:400]}")
        finally:
            page.close()
    from render import fit_upload
    return fit_upload(target, seconds)


def sound_for(formato: dict, config: dict, post: dict | None = None) -> dict:
    """The sound of a learned video: the one you chose for the post, the one taken from its original video, or the
    videos' sound in Ajustes."""
    import store

    for name in ((post or {}).get("video_sound"), formato.get("sound"), config["video"]["sound"]):
        if name:
            try:
                return store.load_sound(name)
            except ValueError:
                continue
    raise RenderError("No hay sonido para el video: poné uno en data/sonidos (python sonido.py <audio> <nombre>)")


def render_post(post_id: str) -> dict:
    """Renders a saved post of a learned formato and marks it ready to publish."""
    import lifecycle
    import store

    config = store.load_config()
    post = store.load_post(post_id)
    if post is None:
        raise RenderError(f"No existe la publicación {post_id}")
    formato = formatos.get(post.get("formato") or "")
    template = formatos.template_path(formato["id"]) if formato else None
    if not formato or not template.exists():
        raise RenderError("El formato de esta publicación ya no existe: descartala o rehacela")
    deck = post["deck"]
    missing = [n for n in deck.get("images") or [] if not (store.IMAGES / n).exists()]
    if missing:
        raise RenderError(f"Faltan fotos en la biblioteca: {', '.join(missing)}")
    images = [data_uri(store.IMAGES / n) for n in deck.get("images") or []]
    import marca

    kit = marca.kit(config)
    brand, link = kit["name"], kit["link"]
    folder = store.post_dir(post_id)
    html = template.read_text(encoding="utf-8")
    sound = sound_for(formato, config, post) if formato["kind"] == "video" else None
    files = stills(formato, html, deck["content"], images, folder / "slides", brand, link, sound, kit)
    video = None
    if formato["kind"] == "video":
        video = render_video(formato, html, deck["content"], images, sound, folder / "video.mp4", brand, link, kit)
    (folder / "caption.txt").write_text(caption_text(deck) + "\n", encoding="utf-8")
    return lifecycle.rendered(post_id, slides=[p.relative_to(store.ROOT).as_posix() for p in files],
                              video=video.relative_to(store.ROOT).as_posix() if video else None, warnings=[])
