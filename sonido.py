"""Measures a sound for videos: where its hits fall and how strong they are, so the cuts land on them.

    python sonido.py <audio> <name>   copies the audio to data/sonidos/ and writes data/sonidos/<name>.json

The json is what video.plan reads: {"file", "duration", "drop", "typing", "hits"}.
- hits: [[seconds, strength 0–1], …] from the drop on: the moments the music hits (a cut or a visual punch goes there);
- drop: the first big hit after a quiet stretch, where the pictures start (None if the song has none);
- typing: the moments before the drop where a typed word can appear, at least TYPING_GAP apart.
Needs ffmpeg in the PATH and numpy.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

RATE = 22050
HOP = 256
WINDOW = 1024
BASS_HZ = 150
MIN_HIT = 0.15  # weaker onsets are noise
KEEP_HIT = 0.35  # hits weaker than this aren't worth a cut
DROP_HIT = 0.8
DROP_QUIET = 0.3  # seconds with no hit over KEEP_HIT before the drop
TYPING_HIT = 0.45
TYPING_GAP = 0.45


def _samples(path: Path):
    import numpy as np

    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                         capture_output=True, check=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return np.frombuffer(raw, dtype=np.float32)


def onsets(path: Path) -> tuple[list[tuple[float, float]], float]:
    """Every onset of the audio as (seconds, strength 0–1), and the duration. The strength is the larger of the
    whole spectrum's and the bass's jump, so both a snare and a kick count."""
    import numpy as np

    samples = _samples(path)
    frames = np.lib.stride_tricks.sliding_window_view(samples, WINDOW)[::HOP] * np.hanning(WINDOW)
    spectrum = np.abs(np.fft.rfft(frames, axis=1))
    freqs = np.fft.rfftfreq(WINDOW, 1 / RATE)

    def flux(band):
        energy = np.log1p(10 * spectrum[:, band])
        rise = np.maximum(0, np.diff(energy, axis=0)).sum(1)
        return rise / (rise.max() or 1)

    strength = np.maximum(flux(freqs > 0), flux(freqs < BASS_HZ))
    times = (np.arange(len(strength)) + 1) * HOP / RATE + WINDOW / 2 / RATE  # the centre of the window
    found = [(round(float(times[i]), 3), round(float(strength[i]), 2)) for i in range(2, len(strength) - 2)
             if strength[i] == strength[i - 2:i + 3].max() and strength[i] > MIN_HIT]
    return found, round(len(samples) / RATE, 3)


def measure(hits: list[tuple[float, float]], duration: float) -> dict:
    """From the onsets, the json video.plan reads (without "file")."""
    strong = [(t, s) for t, s in hits if s >= KEEP_HIT]
    drop = None
    last = 0.0
    for t, s in strong:
        if s >= DROP_HIT and t > 1.0 and t - last >= DROP_QUIET:
            drop = t
            break
        last = t
    typing: list[float] = []
    for t, s in hits:
        if drop is not None and t >= drop - TYPING_GAP:
            break
        if s >= TYPING_HIT and (not typing or t - typing[-1] >= TYPING_GAP):
            typing.append(t)
    after = [[t, s] for t, s in strong if drop is None or t >= drop]
    return {"duration": duration, "drop": drop, "typing": typing, "hits": after}


def save(audio: Path, name: str, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}{audio.suffix.lower()}"
    if audio.resolve() != target.resolve():
        shutil.copyfile(audio, target)
    hits, duration = onsets(target)
    meta = {"file": target.name, **measure(hits, duration)}
    out = folder / f"{name}.json"
    out.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


if __name__ == "__main__":
    import store

    if len(sys.argv) != 3:
        raise SystemExit("Uso: python sonido.py <audio> <nombre>")
    path = save(Path(sys.argv[1]), sys.argv[2], store.SOUNDS)
    data = json.loads(path.read_text(encoding="utf-8"))
    print(f"{path}: drop {data['drop']}, {len(data['typing'])} lugares para tipear, {len(data['hits'])} golpes")
