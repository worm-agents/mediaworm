"""Fixtures shared by the test files: a throwaway data folder, and Claude and rendering faked."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import automation  # noqa: E402
import formatos  # noqa: E402
import marca  # noqa: E402
import photos  # noqa: E402
import pinterest  # noqa: E402
import render  # noqa: E402
import store  # noqa: E402
import tendencias  # noqa: E402
import worm  # noqa: E402
import writer  # noqa: E402


@pytest.fixture
def tmp_store(tmp_path, monkeypatch):
    for name, sub in (("DATA", "data"), ("IMAGES", "data/imagenes"), ("MUSIC", "data/musica"), ("POSTS", "data/posts")):
        monkeypatch.setattr(store, name, tmp_path / sub)
    monkeypatch.setattr(store, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(store, "METRICS_HISTORY", tmp_path / "data" / "metricas.jsonl")
    # The automation state file is bound to the real data/ at import time.
    monkeypatch.setattr(automation, "STATE", tmp_path / "data" / "automatizacion.json")
    monkeypatch.setattr(worm, "STATE", tmp_path / "data" / "gusano.json")
    monkeypatch.setattr(worm, "ACTIVITY", tmp_path / "data" / "actividad.jsonl")
    monkeypatch.setattr(photos, "INDEX", tmp_path / "data" / "fotos.json")
    monkeypatch.setattr(automation, "LOCK", tmp_path / "data" / "pasada.lock")
    monkeypatch.setattr(formatos, "FOLDER", tmp_path / "data" / "formatos")
    monkeypatch.setattr(tendencias, "STATE", tmp_path / "data" / "tendencias.json")
    monkeypatch.setattr(tendencias, "REFERENCES", tmp_path / "data" / "referencias")
    monkeypatch.setattr(store, "SOUNDS", tmp_path / "data" / "sonidos")
    monkeypatch.setattr(marca, "FOLDER", tmp_path / "data" / "marca")
    # Hunting trends is off unless a test turns it on (with a fake scout and fetcher).
    (tmp_path / "config.json").write_text('{"trends": {"enabled": false}}', encoding="utf-8")
    monkeypatch.setattr(tendencias.ClaudeInChromeScout, "find", lambda *a, **k: pytest.fail("the real TikTok was called"))
    monkeypatch.setattr(tendencias.YtDlp, "info", lambda *a, **k: pytest.fail("the real yt-dlp was called"))
    monkeypatch.setattr(tendencias.YtDlp, "prepare", lambda *a, **k: pytest.fail("the real yt-dlp was called"))
    # Never the real Claude, Chrome or Pinterest: a test that needs them fakes them.
    monkeypatch.setattr(writer.llm, "_run", lambda *a, **k: pytest.fail("the real Claude was called"))
    monkeypatch.setattr(pinterest, "save_from_url", lambda *a, **k: pytest.fail("the real Pinterest was called"))
    return tmp_path


WRITTEN = {"hook": "Gancho", "points": [{"title": "A", "body": "a"}, {"title": "B", "body": "b"}],
           "closing": {"title": "Fin", "body": ""}, "caption": "¿Y vos?", "hashtags": ["#uno"]}


@pytest.fixture
def fake_claude_and_render(tmp_store, monkeypatch):
    """Claude answers from `answers` (by schema) and rendering writes empty PNGs instead of launching Playwright."""
    asked = []
    answers = {id(writer.SCHEMA): WRITTEN}

    def ask(system, prompt, schema, model=None):
        asked.append(prompt)
        return answers[id(schema)]

    def render_deck(d, images_dir, out_dir, closing=None, colors=None):
        out_dir.mkdir(parents=True, exist_ok=True)
        files = [out_dir / f"{i + 1:02d}.png" for i in range(len(d["slides"]))]
        for f in files:
            f.write_bytes(b"")
        return files, []

    monkeypatch.setattr(writer.llm, "ask", ask)
    monkeypatch.setattr(render, "render_deck", render_deck)
    monkeypatch.setattr(store, "ROOT", tmp_store)  # slide paths are saved relative to the app folder
    formatos.set_active("frases", False)  # only carousels, unless a test turns the phrases video on
    store.IMAGES.mkdir(parents=True, exist_ok=True)
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        (store.IMAGES / name).write_bytes(b"x")
    return answers, asked
