"""The Marca (brand kit) and the music of each post."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import automation  # noqa: E402
import create  # noqa: E402
import jobs  # noqa: E402
import marca  # noqa: E402
import render_formato  # noqa: E402
import render_video  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import web  # noqa: E402

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


def brand_config(enabled=True):
    config = store.load_config()
    config["carousel"]["closing"] = {"enabled": enabled, "brand": "lifeprime", "link": "lifeprime.app"}
    config["brand"].update(logo="logo.png", wordmark_accent="prime", guide="sobria")
    config["brand"]["colors"]["accent"] = "#ff7e33"
    marca.FOLDER.mkdir(parents=True, exist_ok=True)
    (marca.FOLDER / "logo.png").write_bytes(PNG)
    store.save_config(config)
    return store.load_config()


def test_brand_colors_and_fonts_are_normalized():
    brand = {"colors": {"accent": "F73", "text": "nope"}, "fonts": {"display": "  Anton "}, "logo": "c:\\x\\logo.png"}
    settings._normalize_brand(brand)
    assert brand["colors"]["accent"] == "#ff7733"
    assert brand["colors"]["text"] == settings.DEFAULT_COLORS["text"]
    assert brand["fonts"] == {**settings.DEFAULT_FONTS, "display": "Anton"}
    assert brand["logo"] == "logo.png" and brand["guide"] == ""


def test_the_kit_has_the_logo_the_wordmark_and_the_colors(tmp_store):
    kit = marca.kit(brand_config())
    assert kit["name"] == "lifeprime" and kit["link"] == "lifeprime.app"
    assert kit["logo"].startswith("data:image/png;base64,")
    assert kit["wordmark"] == {"plain": "life", "accent": "prime"}
    assert kit["colors"]["accent"] == "#ff7e33"
    text = marca.describe(brand_config())
    assert "DATA.logo" in text and "«prime» en el acento" in text and "sobria" in text


def test_with_the_closing_off_the_kit_promotes_nothing_but_keeps_the_look(tmp_store):
    kit = marca.kit(brand_config(enabled=False))
    assert (kit["name"], kit["link"], kit["logo"]) == ("", "", "")
    assert kit["colors"]["accent"] == "#ff7e33"
    assert "no promociona nada" in marca.describe(brand_config(enabled=False))


def test_a_plantilla_gets_the_brand_in_data_and_its_fonts_loaded(tmp_store):
    kit = marca.kit(brand_config())
    formato = {"kind": "video", "duration": 10, "sound": None}
    data = render_formato._data(formato, {}, [], kit["name"], kit["link"], None, kit)
    assert data["logo"] == kit["logo"] and data["wordmark"]["accent"] == "prime"
    page = render_formato.page_html("<html><head></head><body></body></html>", data)
    assert "family=Bebas+Neue&" in page and "family=Inter:wght" in page  # one weight only for Bebas Neue


def test_the_phrases_video_closes_with_the_logo_and_the_wordmark(tmp_store):
    kit = marca.kit(brand_config())
    closing = render_video._closing_html("lifeprime", kit)
    assert '<img src="data:image/png' in closing and "<h1>life<b>prime</b></h1>" in closing
    assert "--accent: #ff7e33" in render_video._brand_vars(kit)


# ---------- the web ----------

@pytest.fixture
def client(fake_claude_and_render, monkeypatch):
    monkeypatch.setattr(web, "_task_installed", lambda: True)
    return TestClient(web.app)


def sounds(*names):
    store.SOUNDS.mkdir(parents=True, exist_ok=True)
    for name in names:
        (store.SOUNDS / f"{name}.json").write_text(f'{{"file": "{name}.m4a", "duration": 10}}', encoding="utf-8")
        (store.SOUNDS / f"{name}.m4a").write_bytes(b"")


def test_brand_settings_and_logo_are_saved(client):
    view = client.put("/api/settings", json={"brand": {"colors": {"accent": "#00ff00"}, "wordmark_accent": "prime"}}).json()
    assert view["brand"]["colors"]["accent"] == "#00ff00"
    assert view["brand"]["colors"]["text"] == settings.DEFAULT_COLORS["text"]  # the others stay
    view = client.post("/api/brand/logo?name=Mi Logo.png", content=PNG).json()
    assert view["logo"] == f"/media/marca/{view['brand']['logo']}"
    assert client.get(view["logo"]).content == PNG


def test_a_carousel_can_go_out_with_the_tiktok_sound_you_choose(client):
    post = create.create("Cocinas chicas", ["a.jpg"], "")
    data = client.put(f"/api/posts/{post['id']}/sound", json={"name": "Otra canción", "artist": "X"}).json()
    assert data["sound"]["chosen"] == "Otra canción"
    chosen = store.load_post(post["id"])
    assert automation.sound_for(chosen, store.load_config(), []) == {"name": "Otra canción", "artist": "X"}
    client.put(f"/api/posts/{post['id']}/sound", json={"name": None})
    assert store.load_post(post["id"])["tiktok_sound"] is None


def test_a_video_is_rendered_again_with_the_sound_you_choose(client, monkeypatch):
    sounds("coldnofu", "epica")
    from test_video import video_deck
    post = store.new_post("Tema", video_deck(), "video")
    used = []

    def render(deck, sound, images_dir, out_dir, brand="", kit=None):
        used.append(sound["file"])
        (out_dir / "slides").mkdir(parents=True, exist_ok=True)
        (out_dir / "slides" / "01.png").write_bytes(b"")
        (out_dir / "video.mp4").write_bytes(b"")
        return out_dir / "video.mp4", [out_dir / "slides" / "01.png"], []

    monkeypatch.setattr(render_video, "render_video", render)
    assert [s["name"] for s in client.get("/api/sounds").json()["video"]] == ["coldnofu", "epica"]
    data = client.put(f"/api/posts/{post['id']}/sound", json={"name": "epica"}).json()
    assert used == ["epica.m4a"] and data["sound"] == {"kind": "video", "chosen": "epica", "now": "epica"}
    assert client.put(f"/api/posts/{post['id']}/sound", json={"name": "nada"}).status_code == 422


def test_rebranding_a_builtin_formato_is_refused(client, monkeypatch):
    monkeypatch.setattr(jobs, "start", lambda *a: pytest.fail("no job for a built-in"))
    assert client.post("/api/formatos/frases/rebrand").status_code == 422
    assert client.post("/api/formatos/nope/rebrand").status_code == 404
