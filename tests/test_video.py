"""Video posts: scenes, the timeline on the hits of the sound, writing, creating and publishing a video."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import automation  # noqa: E402
import create  # noqa: E402
import formatos  # noqa: E402
import jobs  # noqa: E402
import lifecycle  # noqa: E402
import photos  # noqa: E402
import render_video  # noqa: E402
import store  # noqa: E402
import tiktok  # noqa: E402
import video  # noqa: E402
import writer  # noqa: E402

# The shape of the coldnofu sound, as sonido.py measured it: typing spots, the drop at 5.294, then hits whose
# strongest are the kicks at 7.105 / 7.523 and 9.346 / 9.764.
SOUND = {"duration": 11.586, "drop": 5.294,
         "typing": [0.615, 1.173, 1.73, 2.299, 2.856, 3.413, 3.947],
         "hits": [[5.294, 0.97], [5.433, 0.36], [5.991, 0.56], [6.42, 0.52], [6.548, 0.45], [7.105, 1.0],
                  [7.523, 0.81], [8.231, 0.52], [8.649, 0.53], [8.789, 0.49], [9.067, 0.67], [9.346, 0.99],
                  [9.764, 1.0], [10.194, 0.39], [10.461, 0.49], [10.89, 0.49], [11.029, 0.4]]}


def scenes(*phrases, hook="Destruí tu zona de confort para crecer", cierre=True):
    out = [{"type": "tipeado", "text": hook}]
    out += [{"type": "frase_imagen", "text": p, "image": "a.jpg", "estilo": "limpio"} for p in phrases]
    return out + ([{"type": "cierre"}] if cierre else [])


def video_deck(**overrides):
    return {"scenes": scenes("Fallar no es una opción."), "caption": "¿Y vos?", "hashtags": ["#disciplina"]} | overrides


# ---------- scenes and the timeline ----------

def test_typed_text_comes_in_chunks_with_short_words_joined_to_the_next():
    assert video.chunks("Destruí tu zona de confort") == ["Destruí", "tu zona", "de confort"]
    assert video.chunks("Hacelo ya") == ["Hacelo ya"]


def test_the_pictures_start_on_the_drop_and_cut_on_the_strongest_kicks():
    timeline = video.plan(scenes("Uno dos.", "Tres cuatro.", "Cinco seis."), SOUND)
    assert [t["type"] for t in timeline] == ["tipeado", "frase_imagen", "frase_imagen", "frase_imagen", "cierre"]
    assert [t["start"] for t in timeline] == [0.0, 5.294, 7.105, 9.346, 10.89]
    assert all(a["end"] == b["start"] for a, b in zip(timeline, timeline[1:])) and timeline[-1]["end"] == 11.586
    # «Destruí / tu zona / de confort / para / crecer»: one chunk per typing spot.
    assert [at for _, at in timeline[0]["chunks"]] == [0.0, 0.615, 1.173, 1.73, 2.299]


def test_kicks_inside_a_picture_make_it_punch():
    timeline = video.plan(scenes("Uno dos.", "Tres cuatro.", "Cinco seis."), SOUND)
    assert timeline[2]["golpes"] == [7.523, 8.231, 8.649, 9.067]
    assert timeline[3]["golpes"] == [9.764]
    assert "golpes" not in timeline[0] and "golpes" not in timeline[-1]


def test_typed_text_that_cant_be_read_before_the_drop_is_an_error():
    early_drop = {**SOUND, "drop": 2.5, "hits": [[2.5, 1.0], [5.0, 0.9]]}
    assert video.plan(scenes("Uno.", hook="uno dos tres cuatro"), early_drop)[1]["start"] == 2.5
    with pytest.raises(video.TimelineError):
        video.plan(scenes("Uno.", hook="uno dos tres cuatro cinco"), early_drop)


def test_without_a_drop_the_pictures_start_on_a_hit_after_the_text():
    sound = {"duration": 8.0, "drop": None, "typing": [0.5, 1.0], "hits": [[1.5, 0.9], [2.2, 0.8], [5.0, 0.9]]}
    timeline = video.plan(scenes("Uno.", "Dos.", hook="Hacé algo hoy", cierre=False), sound)
    assert [t["start"] for t in timeline] == [0.0, 2.2, 5.0]


def test_scenes_that_dont_fit_in_the_sound_are_an_error():
    with pytest.raises(video.TimelineError):
        video.plan(scenes(*["Una frase más."] * 6), SOUND)


def test_sonido_finds_the_drop_the_typing_spots_and_the_hits():
    import sonido
    onsets = [(0.6, 0.7), (0.9, 0.6), (1.2, 0.7), (1.5, 0.2), (1.8, 0.5), (2.0, 0.9), (2.5, 0.3), (3.0, 0.95),
              (3.4, 0.5)]
    measured = sonido.measure(onsets, 4.0)
    assert measured["drop"] == 3.0  # 2.0 is strong but comes right after another hit; 3.0 follows a quiet stretch
    assert measured["typing"] == [0.6, 1.2, 1.8]
    assert measured["hits"] == [[3.0, 0.95], [3.4, 0.5]]


def test_validate_video_checks_words_styles_pictures_and_the_closing_last():
    assert video.validate_video(video_deck(), {"a.jpg"}) == []
    bad = video_deck(scenes=[{"type": "cierre"},
                             {"type": "frase_imagen", "text": "una dos tres cuatro cinco seis siete ocho",
                              "image": "z.jpg", "estilo": "neón"}])
    errors = " · ".join(video.validate_video(bad, {"a.jpg"}))
    assert "el cierre va al final" in errors and "8 palabras" in errors
    assert "estilo" in errors and "z.jpg" in errors


# ---------- writing and creating ----------

def fake_video_render(monkeypatch):
    def render(deck, sound, images_dir, out_dir, brand="", kit=None):
        assert not video.validate_video(deck)
        (out_dir / "slides").mkdir(parents=True, exist_ok=True)
        still = out_dir / "slides" / "01.png"
        still.write_bytes(b"")
        (out_dir / "video.mp4").write_bytes(b"")
        return out_dir / "video.mp4", [still], []

    monkeypatch.setattr(render_video, "render_video", render)
    store.SOUNDS.mkdir(parents=True, exist_ok=True)
    (store.SOUNDS / "coldnofu.json").write_text('{"file": "coldnofu.m4a", "duration": 11.586, "hits": []}',
                                               encoding="utf-8")
    (store.SOUNDS / "coldnofu.m4a").write_bytes(b"")


@pytest.fixture
def with_sounds(tmp_store, monkeypatch):
    monkeypatch.setattr(store, "SOUNDS", tmp_store / "data" / "sonidos")


def test_write_video_puts_one_line_on_each_picture_and_the_brand_at_the_end(fake_claude_and_render):
    answers, asked = fake_claude_and_render
    answers[id(writer.VIDEO_SCHEMA)] = {
        "hook": "Destruí tu zona de confort para crecer rápido ya mismo hoy",  # a word over: cut
        "phrases": [{"text": "Fallar no es una opción.", "estilo": "foco"}, {"text": "Vos elegís.", "estilo": "neón"}],
        "caption": "¿Y vos?", "hashtags": ["disciplina"]}
    config = store.load_config()
    config["carousel"]["closing"] = {"enabled": True, "brand": "lifeprime", "link": ""}
    deck = writer.write_video("Zona de confort", config, ["a.jpg", "b.jpg"])
    assert [s["type"] for s in deck["scenes"]] == ["tipeado", "frase_imagen", "frase_imagen", "cierre"]
    assert len(deck["scenes"][0]["text"].split()) == video.LIMITS["tipeado_words"]
    assert [(s["image"], s["estilo"]) for s in deck["scenes"][1:3]] == [("a.jpg", "foco"), ("b.jpg", "limpio")]
    assert deck["hashtags"] == ["#disciplina"]
    assert "1. a.jpg" in asked[-1] and "2. b.jpg" in asked[-1]


def test_create_auto_makes_a_video_when_it_is_the_phrases_turn(fake_claude_and_render, with_sounds, monkeypatch):
    answers, asked = fake_claude_and_render
    fake_video_render(monkeypatch)
    answers[id(writer.TOPIC_SCHEMA)] = {"topic": "Zona de confort", "notes": "salir de ahí"}
    answers[id(writer.PHOTOS_SCHEMA)] = {"images": ["a.jpg", "b.jpg", "c.jpg"]}
    answers[id(writer.VIDEO_SCHEMA)] = {"hook": "Salí de ahí", "phrases": [{"text": f"Frase {i}", "estilo": "limpio"}
                                                                         for i in range(3)],
                                        "caption": "¿Y vos?", "hashtags": []}
    formatos.set_active("frases", True)
    formatos.set_active("carrusel", False)
    post = create.create_auto()
    assert post["format"] == "video" and post["status"] == "listo" and post["video"].endswith("video.mp4")
    assert [s["image"] for s in post["deck"]["scenes"] if s.get("image")] == ["a.jpg", "b.jpg", "c.jpg"]
    assert any("blanco y negro" in prompt for prompt in asked)  # the pictures were asked for the video's look
    assert photos.usage(store.list_posts()) == {n: [post["id"]] for n in ("a.jpg", "b.jpg", "c.jpg")}


def test_editing_a_video_changes_the_texts_of_its_scenes(fake_claude_and_render, with_sounds, monkeypatch):
    fake_video_render(monkeypatch)
    post = store.new_post("Tema", video_deck(), "video")
    edited = create.edit_texts(post["id"], [{"text": "Nuevo gancho"}, {"text": "Nueva frase."}, {}], "Otra", "#a")
    assert [s.get("text") for s in edited["deck"]["scenes"]] == ["Nuevo gancho", "Nueva frase.", None]
    with pytest.raises(ValueError, match="palabras"):
        create.edit_texts(post["id"], [{"text": "uno " * 9}, {"text": "x"}, {}], "Otra", "")


# ---------- publishing ----------

def test_a_video_goes_up_as_its_mp4_and_without_a_tiktok_sound(tmp_store):
    config = store.load_config()
    config["music"]["sounds"] = [{"name": "Phantom", "artist": "", "active": True}]
    post = {"format": "video", "deck": video_deck(), "slides": ["data/posts/p/slides/01.png"],
            "video": "data/posts/p/video.mp4"}
    prompt = tiktok.publish_prompt(post, config)
    assert "video.mp4" in prompt and "01.png" not in prompt and "?tab=photo" not in prompt
    assert "Phantom" not in prompt and "no agregues sonido" in prompt


def test_the_worm_gives_no_tiktok_sound_to_a_video(tmp_store):
    config = store.load_config()
    config["worm"].update({"paused": False, "times": ["12:00"], "days": list(range(7))})
    config["music"]["sounds"] = [{"name": "Phantom", "artist": "", "active": True}]
    store.save_config(config)
    post = store.new_post("Video", video_deck(), "video")
    lifecycle.rendered(post["id"], ["x.png"], "video.mp4", [])
    automation.tick(datetime(2026, 11, 25, 12, 0), studio=tiktok.FakeStudio())
    done = store.load_post(post["id"])
    assert done["status"] == "publicado" and done["sound"] is None
    assert jobs.status("publish")["state"] == "done"
