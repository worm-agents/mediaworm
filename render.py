"""Turns a deck into 1080×1920 PNGs (and, if asked, an MP4 with music).

Each slide is the picture filling the screen with TikTok-style text on top: a white box behind each
title line and shadowed white body text, so the post reads as native content rather than an ad.
Usage from the command line: python render.py <post id>
"""

from __future__ import annotations

import base64
import html
import shutil
import subprocess
import sys
from pathlib import Path

from deck import caption_text, highlight_segments, validate_deck

SIZE = {"width": 1080, "height": 1920}

# TikTok draws its own UI over the picture: tabs on top, the action rail on the right and the
# caption/music bar at the bottom. Text stays inside this box so nothing is covered.
SAFE_AREA = {"top": 170, "right": 150, "bottom": 500, "left": 70}

FONTS = "https://fonts.googleapis.com/css2?family=TikTok+Sans:wght@600;700&family=Inter:wght@500;600&display=swap"
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}

STYLE = f"""
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: {SIZE['width']}px; height: {SIZE['height']}px; }}
  body {{ background: #000; color: #fff; overflow: hidden;
    font-family: "TikTok Sans", Inter, system-ui, sans-serif; }}
  .bg {{ position: absolute; inset: 0; background-size: cover; background-position: center; }}
  .bg::after {{ content: ""; position: absolute; inset: 0;
    background: linear-gradient(hsl(0 0% 0% / 0.4), hsl(0 0% 0% / 0.12) 45%, hsl(0 0% 0% / 0.12) 55%, hsl(0 0% 0% / 0.5)); }}
  .safe {{ position: absolute; top: {SAFE_AREA['top']}px; right: {SAFE_AREA['right']}px;
    bottom: {SAFE_AREA['bottom']}px; left: {SAFE_AREA['left']}px; display: flex; }}
  .fit {{ flex: 1; min-height: 0; display: flex; flex-direction: column; align-items: center; text-align: center;
    gap: 36px; overflow: hidden; }}
  .fit.top {{ justify-content: flex-start; padding-top: 120px; }}
  .fit.center {{ justify-content: center; }}
  .fit.bottom {{ justify-content: flex-end; }}
  .display {{ font-weight: 600; line-height: 1.42; }}
  .hook .display {{ font-size: 78px; }}
  .point .display, .cta .display {{ font-size: 70px; }}
  .label {{ background: #fff; color: #111; padding: 2px 22px; border-radius: 14px;
    -webkit-box-decoration-break: clone; box-decoration-break: clone; }}
  .label em {{ font-style: normal; color: var(--accent); }}
  .body {{ font-size: 52px; line-height: 1.3; font-weight: 600;
    text-shadow: 0 2px 3px hsl(0 0% 0% / 0.9), 0 0 18px hsl(0 0% 0% / 0.75), 0 4px 40px hsl(0 0% 0% / 0.6); }}
  .body em {{ font-style: normal; color: var(--accent-light); }}
  .pill {{ font-family: Inter, sans-serif; font-size: 40px; font-weight: 600; padding: 18px 34px;
    border-radius: 999px; background: #fff; color: #111; }}
"""


def _rich(text: str) -> str:
    parts = [f"<em>{html.escape(t)}</em>" if hl else html.escape(t) for t, hl in highlight_segments(text)]
    return "".join(parts).replace("\n", "<br>")


def data_uri(path: Path) -> str:
    return f"data:{MIME[path.suffix.lower()]};base64,{base64.b64encode(path.read_bytes()).decode()}"


def slide_html(slide: dict, background: str, closing: dict | None = None, accent: str = "#e8456b",
               accent_light: str = "#ff8fa8") -> str:
    """HTML for one slide. `background` is a data URI; `closing` adds the brand pill to the last slide."""
    kind = slide["type"]
    label = lambda text: f'<span class="label">{_rich(text)}</span>'  # noqa: E731
    if kind == "hook":
        content = f'<h1 class="display">{label(slide["text"])}</h1>'
    else:
        content = f'<h2 class="display">{label(slide["title"])}</h2>'
        if slide.get("body"):
            content += f'<p class="body">{_rich(slide["body"])}</p>'
        if kind == "cta" and closing and closing.get("enabled") and closing.get("link"):
            content += f'<span class="pill">{html.escape(closing["link"])}</span>'
    position = slide.get("position", "bottom")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="{FONTS}">
<style>:root {{ --accent: {accent}; --accent-light: {accent_light}; }}{STYLE}</style></head>
<body class="{kind}"><div class="bg" style="background-image: url('{background}')"></div>
<main class="safe"><section class="fit {position}">{content}</section></main></body></html>"""


_FIT_SCRIPT = """() => {
  const fit = document.querySelector('.fit');
  const texts = [...document.querySelectorAll('.display, .body')];
  const base = texts.map(el => parseFloat(getComputedStyle(el).fontSize));
  const fits = () => fit.scrollHeight <= fit.clientHeight + 1;
  for (let scale = 1; scale >= 0.55; scale -= 0.03) {
    texts.forEach((el, i) => (el.style.fontSize = `${base[i] * scale}px`));
    if (fits()) return true;
  }
  return false;
}"""


class RenderError(RuntimeError):
    pass


def render_deck(deck: dict, images_dir: Path, out_dir: Path, closing: dict | None = None,
                colors: dict | None = None) -> tuple[list[Path], list[str]]:
    """Renders every slide to out_dir/01.png… Returns (files, warnings). Raises RenderError if a slide can't fit."""
    from playwright.sync_api import sync_playwright

    names = {p.name for p in images_dir.iterdir()} if images_dir.exists() else set()
    errors = validate_deck(deck, names)
    if errors:
        raise RenderError("\n".join(errors))
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    files: list[Path] = []
    warnings: set[str] = set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport=SIZE, device_scale_factor=1)
            for index, slide in enumerate(deck["slides"]):
                background = data_uri(images_dir / slide["image"])
                accents = (colors["accent"], colors["accent_light"]) if colors else ("#e8456b", "#ff8fa8")
                page.set_content(slide_html(slide, background, closing, *accents), wait_until="load")
                page.evaluate("() => document.fonts.ready")
                if not page.evaluate("() => [...document.fonts].some(f => f.status === 'loaded')"):
                    warnings.add("No cargaron las fuentes (¿sin internet?): se usó una fuente de reemplazo")
                if not page.evaluate(_FIT_SCRIPT):
                    raise RenderError(f"El texto del slide {index + 1} no entra: acortalo")
                target = out_dir / f"{index + 1:02d}.png"
                page.screenshot(path=str(target))
                files.append(target)
        finally:
            browser.close()
    (out_dir / "caption.txt").write_text(caption_text(deck) + "\n", encoding="utf-8")
    return files, sorted(warnings)


def build_video(slides: list[Path], music: Path | None, target: Path, seconds_per_slide: float = 3) -> Path:
    """Joins the slides into a 1080×1920 MP4, with the song faded out at the end. Needs ffmpeg in the PATH."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RenderError("Para armar el video hace falta ffmpeg (winget install Gyan.FFmpeg)")
    total = seconds_per_slide * len(slides)
    cmd = [ffmpeg, "-y", "-loglevel", "error"]
    for slide in slides:
        cmd += ["-loop", "1", "-t", str(seconds_per_slide), "-i", str(slide)]
    if music:
        cmd += ["-i", str(music)]
    chain = "".join(f"[{i}:v]scale=1080:1920,setsar=1,fps=30[v{i}];" for i in range(len(slides)))
    chain += "".join(f"[v{i}]" for i in range(len(slides))) + f"concat=n={len(slides)}:v=1:a=0,format=yuv420p[v]"
    cmd += ["-filter_complex", chain, "-map", "[v]"]
    if music:
        fade_start = max(0, total - 1.5)
        cmd += ["-map", f"{len(slides)}:a", "-af", f"afade=t=out:st={fade_start}:d=1.5", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-t", str(total), "-movflags", "+faststart", str(target)]
    done = subprocess.run(cmd, capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        raise RenderError(f"ffmpeg falló: {done.stderr.strip()[:400]}")
    return fit_upload(target, total)


# Claude in Chrome uploads a file of at most ~10.4 MB in one go: every video leaves under this, with room to spare.
MAX_VIDEO_BYTES = 9_500_000
AUDIO_KBPS = 128


def fit_upload(video: Path, seconds: float, max_bytes: int = MAX_VIDEO_BYTES) -> Path:
    """Re-encodes `video` in place at the bitrate that makes it fit in `max_bytes`, if it's bigger. Busy plantillas
    (grain, glows) come out of a high-quality encode at 30–40 MB, too big to upload."""
    if not video.exists() or video.stat().st_size <= max_bytes or seconds <= 0:
        return video
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RenderError("Para armar el video hace falta ffmpeg (winget install Gyan.FFmpeg)")
    total_kbps = max_bytes * 0.9 * 8 / 1000 / seconds  # 10 % for the container and the encoder overshooting
    video_kbps = max(300, int(total_kbps - AUDIO_KBPS))
    smaller = video.with_name(video.stem + ".chico.mp4")
    # Few threads: with many, ffmpeg asks for a lot of memory at once and fails on a busy computer.
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-threads", "1", "-i", str(video), "-threads", "1", "-c:v", "libx264",
           "-preset", "medium",
           "-b:v", f"{video_kbps}k", "-maxrate", f"{int(video_kbps * 1.3)}k", "-bufsize", f"{video_kbps * 2}k",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-movflags", "+faststart", str(smaller)]
    done = subprocess.run(cmd, capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode != 0:
        smaller.unlink(missing_ok=True)
        raise RenderError(f"ffmpeg falló al achicar el video: {done.stderr.strip()[:400]}")
    smaller.replace(video)
    if video.stat().st_size > max_bytes * 1.08:  # the upload limit itself has ~10 % over MAX_VIDEO_BYTES
        raise RenderError(f"El video pesa {video.stat().st_size / 1e6:.1f} MB aun achicado: es demasiado para subirlo")
    return video


def render_post(post_id: str) -> dict:
    """Renders a saved post (a carousel here; a video in render_video) with the current settings and marks it
    ready to publish."""
    import lifecycle
    import store

    config = store.load_config()
    post = store.load_post(post_id)
    if post is None:
        raise RenderError(f"No existe la publicación {post_id}")
    if post.get("formato") and post["formato"] not in ("carrusel", "frases"):
        import render_formato
        return render_formato.render_post(post_id)
    if store.post_format(post) == "video":
        import render_video
        return render_video.render_post(post_id)
    folder = store.post_dir(post_id)
    files, warnings = render_deck(post["deck"], store.IMAGES, folder / "slides", config["carousel"]["closing"],
                                  colors=config["brand"]["colors"])
    video = None
    music = config["music"]
    if music["mode"] == "mp3":
        song = store.MUSIC / music["mp3"] if music["mp3"] else None
        if song is None or not song.exists():
            raise RenderError("Elegí un MP3 en Configuración → Música, o cambiá al sonido de TikTok")
        video = build_video(files, song, folder / "video.mp4", music["seconds_per_slide"])
    return lifecycle.rendered(
        post_id,
        slides=[p.relative_to(store.ROOT).as_posix() for p in files],
        video=video.relative_to(store.ROOT).as_posix() if video else None,
        warnings=warnings,
    )


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        result = render_post(arg)
        print(f"{arg}: {len(result['slides'])} slides")
