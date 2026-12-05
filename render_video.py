"""Turns a video deck into a 1080×1080 MP4 cut to the beat of its sound.

All the scenes go in one HTML page; a small script shows what is on screen at time t (seek). Playwright steps
through the video at FPS, takes a picture of each frame and pipes it to ffmpeg, which adds the sound. Timing is
decided here in Python (video.plan); the page only shows it, so every render of the same deck is identical.
Usage from the command line: python render_video.py <post id>
"""

from __future__ import annotations

import html
import json
import shutil
import subprocess
import sys
from pathlib import Path

from deck import caption_text, visible_text
from render import RenderError, data_uri
from video import plan, validate_video, words

SIZE = {"width": 1080, "height": 1080}
FPS = 30
FLASH = 0.18  # seconds the white flash lasts when a picture comes in
REVEAL = 0.6  # at most this long for the words of a line over a picture to appear
ZOOM = 0.07  # how much a picture grows while it's on screen
PUNCH = 0.06  # how much more it grows for an instant on a hit of the music (a golpe)
PUNCH_SECONDS = 0.22  # how long a golpe takes to fade
PUNCH_FLASH = 0.35  # how white the flash of a golpe is

FONTS = ("https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1"
         "&family=Archivo+Black&family=Inter:wght@500;600&display=swap")

STYLE = f"""
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{ width: {SIZE['width']}px; height: {SIZE['height']}px; overflow: hidden; background: #000; }}
  .scene {{ position: absolute; inset: 0; display: none; overflow: hidden; }}
  .w {{ visibility: hidden; }}
  .on {{ visibility: visible; }}

  .tipeado {{ background: #f7f6f2; color: #141414; display: none; align-items: center; justify-content: center;
    padding: 0 110px; }}
  .tipeado p {{ font-family: "Instrument Serif", Georgia, serif; font-size: 84px; line-height: 1.12;
    text-align: center; letter-spacing: -0.5px; }}

  .pic {{ position: absolute; inset: -2px; background-size: cover; background-position: center;
    filter: grayscale(1) contrast(1.35) brightness(0.92); transform-origin: center; }}
  .frase p {{ position: absolute; font-family: "Instrument Serif", Georgia, serif; line-height: 1.15; }}
  .limpio .pic::after {{ content: ""; position: absolute; inset: 0;
    background: linear-gradient(hsl(0 0% 0% / 0.55), hsl(0 0% 0% / 0.1) 55%, hsl(0 0% 0% / 0.35)); }}
  .limpio p {{ top: 150px; left: 90px; right: 90px; color: #fff; font-size: 70px; font-style: italic;
    text-shadow: 0 2px 4px hsl(0 0% 0% / 0.8), 0 0 30px hsl(0 0% 0% / 0.6); }}
  .resaltado .pic {{ filter: grayscale(1) contrast(1.1) brightness(1.15); opacity: 0.55; }}
  .resaltado {{ background: #d9d6cf; }}
  .resaltado p {{ inset: 0; display: flex; align-items: center; justify-content: center; text-align: center;
    padding: 0 100px; color: #111; font-size: 72px; }}
  .resaltado p span {{ display: inline; }}
  .resaltado .hl {{ background: #d4f03c; padding: 0 10px; -webkit-box-decoration-break: clone;
    box-decoration-break: clone; }}
  .foco .glow {{ position: absolute; left: 70px; top: 50%; width: 520px; height: 520px; margin-top: -260px;
    border-radius: 50%; background: radial-gradient(circle, #fff 0 45%, hsl(0 0% 100% / 0.85) 58%, hsl(0 0% 100% / 0) 72%); }}
  .foco p {{ left: 110px; width: 440px; top: 50%; transform: translateY(-50%); text-align: center; color: #111;
    font-size: 62px; }}

  .cierre {{ background: var(--bg); align-items: center; justify-content: center; flex-direction: column;
    gap: 34px; }}
  .cierre img {{ width: 260px; height: 260px; border-radius: 56px;
    box-shadow: 0 0 120px color-mix(in srgb, var(--accent) 45%, transparent); }}
  .cierre h1 {{ font-family: var(--display), "Archivo Black", Inter, sans-serif; color: var(--text); font-size: 150px;
    font-weight: 400; letter-spacing: 14px; line-height: 1; }}
  .cierre h1 b {{ color: var(--accent); font-weight: 400; }}
  .cierre p {{ font-family: var(--mono), monospace; color: var(--muted); font-size: 30px; letter-spacing: 2px; }}

  .flash {{ position: absolute; inset: 0; background: #fff; opacity: 0; pointer-events: none; }}
  .mark {{ position: absolute; left: 0; right: 0; bottom: 34px; text-align: center; font-family: var(--display),
    "Archivo Black", Inter, sans-serif; font-size: 30px; letter-spacing: 6px; text-transform: uppercase; color: #fff;
    opacity: 0.8; text-shadow: 0 1px 3px hsl(0 0% 0% / 0.6); }}
  .mark b {{ color: var(--accent); font-weight: inherit; }}
  .mark.dark {{ color: var(--muted); text-shadow: none; }}
"""

SEEK = """
const scenes = [...document.querySelectorAll('.scene')];
const flash = document.querySelector('.flash');
const mark = document.querySelector('.mark');
window.seek = (t) => {
  let current = null;
  for (const s of scenes) {
    const on = t >= +s.dataset.start && t < +s.dataset.end;
    s.style.display = on ? (s.dataset.flex ? 'flex' : 'block') : 'none';
    if (on) current = s;
  }
  if (!current) current = scenes[scenes.length - 1];
  current.style.display = current.dataset.flex ? 'flex' : 'block';
  for (const w of current.querySelectorAll('[data-at]')) w.classList.toggle('on', t >= +w.dataset.at);
  const start = +current.dataset.start, end = +current.dataset.end;
  // A golpe: on a hit of the music the picture jumps a little bigger and flashes, then settles.
  let punch = 0;
  for (const g of (current.dataset.golpes || '').split(',').filter(Boolean).map(Number)) {
    if (t >= g) punch = Math.max(punch, 1 - (t - g) / PUNCH_SECONDS);
  }
  const pic = current.querySelector('.pic');
  if (pic) pic.style.transform = `scale(${1 + ZOOM * Math.min(1, (t - start) / (end - start)) + PUNCH * punch})`;
  const entry = current.dataset.flash ? Math.max(0, 1 - (t - start) / FLASH) : 0;
  flash.style.opacity = Math.max(entry, PUNCH_FLASH * punch);
  if (mark) {
    mark.style.display = current.classList.contains('cierre') ? 'none' : 'block';
    mark.classList.toggle('dark', current.classList.contains('tipeado'));
  }
};
"""


def _words_html(text: str, start: float, end: float, wrap: str = "") -> str:
    """The words of a line over a picture, appearing one after another in the first moments of the scene."""
    items = words(text)
    step = min(REVEAL, (end - start) * 0.4) / max(1, len(items))
    cls = f"w {wrap}".strip()
    return " ".join(f'<span class="{cls}" data-at="{start + i * step:.3f}">{html.escape(w)}</span>'
                    for i, w in enumerate(items))


def _brand_vars(kit: dict | None) -> str:
    """The Marca's colors and fonts as CSS variables (neutral ones when there's no kit)."""
    colors = (kit or {}).get("colors") or {"background": "#000", "text": "#fff", "muted": "#8a8a8a", "accent": "#fff"}
    fonts = (kit or {}).get("fonts") or {"display": "Archivo Black", "mono": "Inter"}
    return (f":root {{ --bg: {colors['background']}; --text: {colors['text']}; --muted: {colors['muted']}; "
            f"--accent: {colors['accent']}; --display: \"{fonts['display']}\"; --mono: \"{fonts['mono']}\"; }}")


def _wordmark_html(brand: str, kit: dict | None) -> str:
    mark = (kit or {}).get("wordmark") or {"plain": brand, "accent": ""}
    return html.escape(mark["plain"]) + (f"<b>{html.escape(mark['accent'])}</b>" if mark["accent"] else "")


def _closing_html(brand: str, kit: dict | None) -> str:
    """The brand at the end: the logo, the wordmark (its accent part in the accent color) and the link."""
    kit = kit or {}
    logo = f'<img src="{kit["logo"]}" alt="">' if kit.get("logo") else ""
    words = _wordmark_html(brand, kit)
    link = f"<p>{html.escape(kit['link'])}</p>" if kit.get("link") else ""
    return f"{logo}<h1>{words}</h1>{link}"


def scene_html(item: dict, images_dir: Path, brand: str, kit: dict | None = None) -> str:
    kind = item["type"]
    attrs = f'data-start="{item["start"]:.3f}" data-end="{item["end"]:.3f}"'
    if kind == "tipeado":
        # Every chunk is laid out from the start (hidden), so the line doesn't move as words appear.
        spans = " ".join(f'<span class="w" data-at="{at:.3f}">{html.escape(text)}</span>' for text, at in item["chunks"])
        return f'<section class="scene tipeado" data-flex="1" {attrs}><p>{spans}</p></section>'
    if kind == "cierre":
        return f'<section class="scene cierre" data-flex="1" data-flash="1" {attrs}>{_closing_html(brand, kit)}</section>'
    estilo = item.get("estilo") or "limpio"
    picture = f'<div class="pic" style="background-image: url(\'{data_uri(images_dir / item["image"])}\')"></div>'
    glow = '<div class="glow"></div>' if estilo == "foco" else ""
    line = _words_html(visible_text(item["text"]), item["start"], item["end"], "hl" if estilo == "resaltado" else "")
    golpes = ",".join(f"{g:.3f}" for g in item.get("golpes") or [])
    return (f'<section class="scene frase {estilo}" data-flash="1" data-golpes="{golpes}" {attrs}>'
            f'{picture}{glow}<p>{line}</p></section>')


def video_html(timeline: list[dict], images_dir: Path, brand: str = "", kit: dict | None = None) -> str:
    import marca
    scenes = "\n".join(scene_html(item, images_dir, brand, kit) for item in timeline)
    fonts = "".join(f'<link rel="stylesheet" href="{href}">' for href in marca.fonts_links(kit)) if kit else ""
    mark = f'<div class="mark">{_wordmark_html(brand, kit)}</div>' if brand else ""
    script = (f"const ZOOM = {ZOOM}, FLASH = {FLASH}, PUNCH = {PUNCH}, PUNCH_SECONDS = {PUNCH_SECONDS}, "
              f"PUNCH_FLASH = {PUNCH_FLASH};\n{SEEK}")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="{FONTS}">{fonts}<style>{_brand_vars(kit)}{STYLE}</style></head>
<body>{scenes}<div class="flash"></div>{mark}<script>{script}</script></body></html>"""


def _ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RenderError("Para armar el video hace falta ffmpeg (winget install Gyan.FFmpeg)")
    return ffmpeg


def render_video(deck: dict, sound: dict, images_dir: Path, out_dir: Path, brand: str = "",
                 kit: dict | None = None) -> tuple[Path, list[Path], list[str]]:
    """Renders the video to out_dir/video.mp4 and a still of each scene to out_dir/slides/01.png… (for the app).
    `sound` is what store.load_sound returns. Returns (video, stills, warnings)."""
    from playwright.sync_api import sync_playwright

    names = {p.name for p in images_dir.iterdir()} if images_dir.exists() else set()
    errors = validate_video(deck, names)
    if errors:
        raise RenderError("\n".join(errors))
    scenes = [s for s in deck["scenes"] if s["type"] != "cierre" or brand]
    timeline = plan(scenes, sound)
    stills_dir = out_dir / "slides"
    if stills_dir.exists():
        shutil.rmtree(stills_dir)
    stills_dir.mkdir(parents=True)
    target = out_dir / "video.mp4"
    duration = float(sound["duration"])
    warnings: set[str] = set()
    cmd = [_ffmpeg(), "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
           "-i", str(sound["path"]), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.3f}", "-movflags", "+faststart",
           str(target)]
    stills: list[Path] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport=SIZE, device_scale_factor=1)
            page.set_content(video_html(timeline, images_dir, brand, kit), wait_until="load")
            page.evaluate("() => document.fonts.ready")
            if not page.evaluate("() => [...document.fonts].some(f => f.status === 'loaded')"):
                warnings.add("No cargaron las fuentes (¿sin internet?): se usó una fuente de reemplazo")
            for index, item in enumerate(timeline):
                page.evaluate("t => seek(t)", item["start"] + (item["end"] - item["start"]) * 0.75)
                still = stills_dir / f"{index + 1:02d}.png"
                page.screenshot(path=str(still))
                stills.append(still)
            ffmpeg = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                for frame in range(int(duration * FPS) + 1):
                    page.evaluate("t => seek(t)", frame / FPS)
                    ffmpeg.stdin.write(page.screenshot(type="jpeg", quality=92))
            finally:
                ffmpeg.stdin.close()
                error = ffmpeg.stderr.read().decode(errors="replace")
                ffmpeg.wait()
            if ffmpeg.returncode != 0:
                raise RenderError(f"ffmpeg falló: {error.strip()[:400]}")
        finally:
            browser.close()
    from render import fit_upload
    fit_upload(target, duration)
    (out_dir / "caption.txt").write_text(caption_text(deck) + "\n", encoding="utf-8")
    return target, stills, sorted(warnings)


def render_post(post_id: str) -> dict:
    """Renders a saved video post with the current settings and marks it ready to publish."""
    import lifecycle
    import store

    config = store.load_config()
    post = store.load_post(post_id)
    if post is None:
        raise RenderError(f"No existe la publicación {post_id}")
    import marca
    try:
        sound = store.load_sound(post.get("video_sound") or config["video"]["sound"])
    except ValueError as exc:
        raise RenderError(str(exc)) from exc
    kit = marca.kit(config)
    folder = store.post_dir(post_id)
    target, stills, warnings = render_video(post["deck"], sound, store.IMAGES, folder, kit["name"], kit=kit)
    return lifecycle.rendered(
        post_id,
        slides=[p.relative_to(store.ROOT).as_posix() for p in stills],
        video=target.relative_to(store.ROOT).as_posix(),
        warnings=warnings,
    )


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(json.dumps(render_post(arg)["video"]))
