import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import automation  # noqa: E402
import create  # noqa: E402
import deck  # noqa: E402
import jobs  # noqa: E402
import lifecycle  # noqa: E402
import llm  # noqa: E402
import photos  # noqa: E402
import pinterest  # noqa: E402
import publisher  # noqa: E402
import render  # noqa: E402
import settings  # noqa: E402
import store  # noqa: E402
import tiktok  # noqa: E402
import worm  # noqa: E402
import writer  # noqa: E402


def make_deck(**overrides):
    base = {
        "slides": [
            {"type": "hook", "text": "El *truco* de Séneca", "image": "a.jpg", "position": "bottom"},
            {"type": "point", "title": "Uno", "body": "Texto", "image": "b.jpg"},
            {"type": "cta", "title": "Cierre", "image": "a.jpg"},
        ],
        "caption": "¿Qué opinás?",
        "hashtags": ["#estoicismo", "#disciplina"],
    }
    base.update(overrides)
    return base


def test_valid_deck_has_no_errors():
    assert deck.validate_deck(make_deck(), {"a.jpg", "b.jpg"}) == []


def test_first_slide_must_be_hook_and_only_one_hook():
    d = make_deck()
    d["slides"][0]["type"] = "point"
    d["slides"][0]["title"] = "x"
    d["slides"][1] = {"type": "hook", "text": "otro", "image": "a.jpg"}
    errors = deck.validate_deck(d)
    assert any("Slide 1" in e for e in errors)
    assert any("solo el primer slide" in e for e in errors)


def test_limits_count_visible_text_only():
    d = make_deck()
    d["slides"][0]["text"] = "*" + "a" * deck.LIMITS["hook"] + "*"
    assert deck.validate_deck(d) == []
    d["slides"][0]["text"] = "a" * (deck.LIMITS["hook"] + 1)
    assert any("caracteres" in e for e in deck.validate_deck(d))


def test_missing_image_in_library_is_reported():
    errors = deck.validate_deck(make_deck(), {"a.jpg"})
    assert any("b.jpg" in e for e in errors)


def test_hashtags_are_normalized_and_validated():
    assert deck.normalize_hashtags("#gym, disciplina  #gym") == ["#gym", "#disciplina"]
    assert any("hashtag" in e for e in deck.validate_deck(make_deck(hashtags=["sin numeral"])))


def test_highlight_segments_and_caption():
    assert deck.highlight_segments("a *b* c *d") == [("a ", False), ("b", True), (" c *d", False)]
    assert deck.caption_text(make_deck()) == "¿Qué opinás?\n\n#estoicismo #disciplina"


def test_slide_html_escapes_and_highlights():
    html = render.slide_html({"type": "hook", "text": "<b>hola</b> *vos*", "position": "top"}, "data:x")
    assert "&lt;b&gt;hola&lt;/b&gt;" in html and "<em>vos</em>" in html and "fit top" in html


def test_closing_pill_only_when_enabled():
    slide = {"type": "cta", "title": "Fin"}
    assert "pill" not in render.slide_html(slide, "data:x").split("</style>")[1]
    on = render.slide_html(slide, "data:x", {"enabled": True, "link": "lifeprime.app"})
    assert "lifeprime.app" in on


def test_posts_roundtrip(tmp_store):
    post = store.new_post("Séneca y el tiempo", make_deck())
    assert post["id"].split("-")[2:4] == ["seneca", "y"]
    store.update_post(post["id"], status="listo", log_message="ok")
    loaded = store.load_post(post["id"])
    assert loaded["status"] == "listo" and loaded["log"][-1]["message"] == "ok"
    assert [p["id"] for p in store.list_posts()] == [post["id"]]
    store.delete_post(post["id"])
    assert store.list_posts() == []


def test_post_id_cannot_escape_folder():
    with pytest.raises(ValueError):
        store.post_dir("../config")


def test_add_file_sanitizes_and_deduplicates(tmp_store):
    first = store.add_file(store.IMAGES, "Mi Foto (1).JPEG", b"x", store.IMAGE_EXTENSIONS)
    second = store.add_file(store.IMAGES, "mi foto 1.jpg", b"y", store.IMAGE_EXTENSIONS)
    assert first.name == "mi-foto-1.jpg" and second.name == "mi-foto-1-2.jpg"
    with pytest.raises(ValueError):
        store.add_file(store.IMAGES, "script.exe", b"z", store.IMAGE_EXTENSIONS)
    with pytest.raises(ValueError):
        store.delete_file(store.IMAGES, "../config.json")


def test_config_merges_new_defaults(tmp_store):
    store.CONFIG.write_text('{"account": {"tiktok_handle": "@yo"}}', encoding="utf-8")
    config = store.load_config()
    assert config["account"]["tiktok_handle"] == "@yo"
    assert config["account"]["language"] == "es" and config["music"]["mode"] == "tiktok"


def test_pinterest_prefers_original_size():
    page = ('<meta property="og:image" content="https://i.pinimg.com/736x/ab/cd/ef/abcdef.jpg">'
            '"url":"https:\\/\\/i.pinimg.com\\/236x\\/11\\/22\\/33\\/thumb.jpg"')
    urls = pinterest.candidates_from_page(page)
    assert urls[0] == "https://i.pinimg.com/originals/ab/cd/ef/abcdef.jpg"
    assert all("thumb" not in u for u in urls)


def test_pinterest_rejects_other_sites():
    with pytest.raises(pinterest.PinterestError):
        pinterest.save_from_url("https://example.com/foto.jpg")


def test_metrics_match_by_url_then_caption():
    posts = [
        {"id": "a", "status": "publicado", "tiktok_url": "https://www.tiktok.com/@yo/photo/1", "deck": {"caption": "x"}},
        {"id": "b", "status": "publicado", "tiktok_url": None, "deck": {"caption": "Séneca, año 49: ¿cuántas horas regalaste?"}},
        {"id": "c", "status": "borrador", "deck": {"caption": "Séneca, año 49"}},
    ]
    rows = [
        {"url": "https://www.tiktok.com/@yo/photo/1?lang=es", "description": "otra cosa", "views": 10},
        {"url": "https://www.tiktok.com/@yo/photo/2", "description": "Seneca, ano 49: ¿cuantas horas regalaste? #x", "views": 99},
    ]
    matched = publisher.match_metrics(posts, rows)
    assert matched["a"]["views"] == 10 and matched["b"]["views"] == 99 and "c" not in matched


def test_publish_prompt_lists_files_in_order_and_caption(tmp_store):
    config = store.load_config()
    config["account"]["tiktok_handle"] = "@yo"
    config["music"]["sounds"] = [{"name": "Viejo", "artist": "", "active": False}, {"name": "MAMA MA", "artist": "", "active": True}]
    post = {"deck": make_deck(), "slides": ["data/posts/p/slides/01.png", "data/posts/p/slides/02.png"], "video": None}
    prompt = tiktok.publish_prompt(post, config)
    assert prompt.index("01.png") < prompt.index("02.png")
    assert "@yo" in prompt and "«MAMA MA»" in prompt and "Viejo" not in prompt and "#estoicismo #disciplina" in prompt
    assert "?tab=photo" in prompt and "una sola vez" in prompt


def test_writer_builds_deck_from_claude_output(monkeypatch, tmp_store):
    config = store.load_config()
    config["carousel"]["slides"] = 4
    config["carousel"]["fixed_hashtags"] = ["#fijo"]
    fake = {"hook": "Gancho", "points": [{"title": "A", "body": "a"}, {"title": "B", "body": "b"}, {"title": "C", "body": ""}],
            "closing": {"title": "Fin", "body": ""}, "caption": " ¿Y vos? ", "hashtags": ["#fijo", "uno", "#dos"]}
    monkeypatch.setattr(writer.llm, "ask", lambda *a, **k: fake)
    d = writer.write_deck("tema", config, ["a.jpg", "b.jpg"])
    assert [s["type"] for s in d["slides"]] == ["hook", "point", "point", "cta"]
    assert [s["image"] for s in d["slides"]] == ["a.jpg", "b.jpg", "a.jpg", "b.jpg"]
    assert d["hashtags"] == ["#fijo", "#uno", "#dos"] and d["caption"] == "¿Y vos?"
    assert deck.validate_deck(d, {"a.jpg", "b.jpg"}) == []


def saved_config(raw: dict) -> dict:
    store.CONFIG.write_text(json.dumps(raw), encoding="utf-8")
    return store.load_config()


def test_config_slide_count_keeps_room_for_a_point_and_respects_the_maximum(tmp_store):
    assert saved_config({"carousel": {"slides": 4}})["carousel"]["slides"] == 4
    assert saved_config({"carousel": {"slides": None}})["carousel"]["slides"] == 5
    assert saved_config({"carousel": {"slides": "x"}})["carousel"]["slides"] == 5
    assert saved_config({"carousel": {"slides": 1}})["carousel"]["slides"] == deck.LIMITS["min_slides"] + 1
    assert saved_config({"carousel": {"slides": 99}})["carousel"]["slides"] == deck.LIMITS["max_slides"]


def test_config_migrates_the_old_single_sound(tmp_store):
    music = saved_config({"music": {"tiktok_sound": " MAMA MA ", "sounds": []}})["music"]
    assert music["sounds"] == [{"name": "MAMA MA", "artist": "", "active": True}] and "tiktok_sound" not in music
    # A list already there wins over the old single sound.
    music = saved_config({"music": {"tiktok_sound": "Viejo", "sounds": [{"name": "Nuevo"}]}})["music"]
    assert music["sounds"] == [{"name": "Nuevo", "artist": "", "active": True}]


def test_config_cleans_sounds_and_unknown_choices(tmp_store):
    config = saved_config({"music": {"sounds": [{"name": "  "}, {"name": "A", "artist": None, "active": False}, "basura"],
                                     "rotation": "loca", "mode": "radio", "seconds_per_slide": 0},
                           "carousel": {"text_position": "izquierda", "fixed_hashtags": None},
                           "publishing": {"visibility": "amigos"}})
    assert config["music"]["sounds"] == [{"name": "A", "artist": "", "active": False}]
    assert (config["music"]["rotation"], config["music"]["mode"], config["music"]["seconds_per_slide"]) == ("order", "tiktok", 3)
    assert config["carousel"]["text_position"] == "bottom" and config["carousel"]["fixed_hashtags"] == []
    assert config["publishing"]["visibility"] == "everyone"
    assert settings.active_sounds(config) == []


def test_old_config_gets_the_worm_knobs_with_defaults(tmp_store):
    config = saved_config({"account": {"niche": "deco"}, "music": {"sounds": []}})
    assert config["worm"] == {"paused": True, "times": ["12:00", "19:00"], "days": list(range(7)), "rumbo": "",
                              "buffer": 3, "pass_every_minutes": 5, "metrics_every_hours": 12.0}
    assert config["video"] == {"sound": "coldnofu", "phrases": 3}
    assert config["photos"] == {"auto_search": False, "boards": []}
    assert config["account"]["context"] == "" and "automation" not in config


def test_config_migrates_automation_into_the_worm(tmp_store):
    worm = saved_config({"automation": {"enabled": True, "times": ["9:30", "18:00"], "days": [0, 2],
                                        "metrics_every_hours": 6}})["worm"]
    assert (worm["paused"], worm["times"], worm["days"], worm["metrics_every_hours"]) == (False, ["09:30", "18:00"], [0, 2], 6)
    assert saved_config({"automation": {"enabled": False}})["worm"]["paused"] is True
    assert saved_config({"automation": {"times": ["12:00"]}})["worm"]["paused"] is True


def test_config_normalizes_out_of_range_worm_knobs(tmp_store):
    config = saved_config({"worm": {"paused": 0, "buffer": 0, "pass_every_minutes": "x", "rumbo": "  más baños  ",
                                    "times": ["25:00", "8:00", "08:00", "nada"], "days": [9, 1, 1, "lun"],
                                    "metrics_every_hours": -3},
                           "photos": {"auto_search": 1, "boards": [" https://pin.it/a ", "", "https://pin.it/a", None]}})
    worm = config["worm"]
    assert (worm["paused"], worm["buffer"], worm["pass_every_minutes"], worm["rumbo"]) == (False, 1, 5, "más baños")
    assert (worm["times"], worm["days"], worm["metrics_every_hours"]) == (["08:00"], [1], 0.0)
    assert config["photos"] == {"auto_search": True, "boards": ["https://pin.it/a"]}
    assert saved_config({"worm": {"buffer": 7, "pass_every_minutes": 0}})["worm"]["pass_every_minutes"] == 1


def test_normalized_config_round_trips(tmp_store):
    config = saved_config({"music": {"tiktok_sound": "MAMA MA"}, "carousel": {"slides": 99},
                           "automation": {"enabled": True, "times": ["7:00"]}})
    store.save_config(config)
    assert json.loads(store.CONFIG.read_text(encoding="utf-8")) == config
    assert store.load_config() == config


# ---------- creating a carousel ----------

def test_create_writes_saves_and_renders_into_the_queue(fake_claude_and_render):
    post = create.create("Séneca y el tiempo", ["b.jpg", "a.jpg"], "que sea una pregunta")
    assert post["status"] == "listo" and len(post["slides"]) == 4
    saved = store.load_post(post["id"])
    assert saved["topic"] == "Séneca y el tiempo" and saved["status"] == "listo"
    assert [s["image"] for s in saved["deck"]["slides"]] == ["b.jpg", "a.jpg", "b.jpg", "a.jpg"]
    assert "que sea una pregunta" in fake_claude_and_render[1][0]
    assert [p["id"] for p in lifecycle.queue(store.list_posts())] == [post["id"]]


def test_create_without_images_saves_nothing(fake_claude_and_render):
    with pytest.raises(ValueError):
        create.create("tema", [])
    assert store.list_posts() == []


def test_create_auto_picks_a_new_topic_and_only_library_pictures(fake_claude_and_render):
    answers, asked = fake_claude_and_render
    answers[id(writer.TOPIC_SCHEMA)] = {"topic": "Marco Aurelio", "notes": "el ángulo"}
    answers[id(writer.PHOTOS_SCHEMA)] = {"images": ["c.jpg", "inventada.jpg", "a.jpg"]}
    create.create("Séneca y el tiempo", ["a.jpg"])
    post = create.create_auto()
    assert post["topic"] == "Marco Aurelio" and post["status"] == "listo"
    assert [s["image"] for s in post["deck"]["slides"]][:2] == ["c.jpg", "a.jpg"]
    assert "Séneca y el tiempo" in asked[1]  # the past topics go into the topic prompt
    assert "Marco Aurelio" in asked[2] and "el ángulo" in asked[2]  # the pictures are picked for the topic
    assert "Creado solo por Claude con «Carrusel clásico». Enfoque: el ángulo" in str(store.load_post(post["id"]).get("log"))


def test_create_auto_without_pictures_asks_for_some(tmp_store, monkeypatch):
    monkeypatch.setattr(writer.llm, "ask", lambda *a, **k: pytest.fail("Claude shouldn't be asked"))
    with pytest.raises(ValueError, match="No hay fotos"):
        create.create_auto()


def topic_config(rumbo=""):
    config = store.load_config()
    config["account"].update(niche="decoración", context="Departamentos chicos en alquiler", instructions="Nada de marcas")
    config["worm"]["rumbo"] = rumbo
    return config


def test_topic_prompt_without_rumbo_or_past_topics(tmp_store):
    prompt = writer.topic_prompt(topic_config(), [])
    assert "decoración" in prompt and "Departamentos chicos en alquiler" in prompt and "Nada de marcas" in prompt
    assert "Rumbo" not in prompt and "no repitas" not in prompt


def test_topic_prompt_puts_the_rumbo_first_and_lists_what_not_to_repeat(tmp_store):
    prompt = writer.topic_prompt(topic_config("más baños, menos cocinas"), ["Cocinas chicas", "Luz natural"])
    assert "lo más importante ahora: más baños, menos cocinas" in prompt
    assert "- Cocinas chicas\n- Luz natural" in prompt


def test_pick_topic_asks_claude_without_the_pictures(tmp_store, monkeypatch):
    asked = []
    monkeypatch.setattr(writer.llm, "ask", lambda system, prompt, schema, model=None: asked.append((prompt, schema))
                        or {"topic": " Baños sin ventana ", "notes": " trucos de luz "})
    assert writer.pick_topic(topic_config(), ["Cocinas chicas"]) == {"topic": "Baños sin ventana", "notes": "trucos de luz"}
    assert asked[0][1] is writer.TOPIC_SCHEMA and "jpg" not in asked[0][0]


def test_recent_topics_are_the_queue_and_the_last_published(tmp_store):
    posts = [{"topic": t, "status": s} for t, s in [("Nuevo", "listo"), ("Borrador", "borrador"), ("Pub1", "publicado"),
                                                    ("Pub2", "publicado"), ("Pub3", "publicado"), ("Nuevo", "listo")]]
    assert create.recent_topics(posts, published=2) == ["Nuevo", "Borrador", "Pub1", "Pub2"]


# ---------- automation ----------

from datetime import datetime, timedelta  # noqa: E402

AUTO = {"enabled": True, "times": ["12:00", "19:00"], "days": list(range(7))}


def test_due_slot_within_grace_and_not_done():
    now = datetime(2026, 11, 24, 19, 30)
    assert automation.due_slot(now, AUTO, {}) == datetime(2026, 11, 24, 19, 0)
    assert automation.due_slot(now, AUTO, {"2026-11-24 19:00": "x"}) is None  # 12:00 is past the grace period
    assert automation.due_slot(datetime(2026, 11, 24, 11, 0), AUTO, {}) is None
    assert automation.due_slot(datetime(2026, 11, 24, 19, 30), {**AUTO, "days": [0]}, {}) is None  # a Tuesday


def test_upcoming_slots_skip_done_and_days():
    slots = automation.upcoming_slots(datetime(2026, 11, 24, 15, 0), {**AUTO, "days": [1, 2]}, 3)
    assert [s.strftime("%a %H:%M") for s in slots] == ["Tue 19:00", "Wed 12:00", "Wed 19:00"]


def test_sound_rotation_uses_least_recent():
    config = {"music": {"rotation": "order", "sounds": [
        {"name": "A", "active": True}, {"name": "B", "active": True}, {"name": "C", "active": False}]}}
    posts = [{"sound": "A", "published_at": "2026-11-23T10:00"}]
    assert automation.next_sound(config, posts)["name"] == "B"
    posts.append({"sound": "B", "published_at": "2026-11-23T12:00"})
    assert automation.next_sound(config, posts)["name"] == "A"  # C is not in use
    config["music"]["rotation"] = "fixed"
    assert automation.next_sound(config, posts)["name"] == "A"


def test_queue_is_ready_posts_oldest_first():
    posts = [{"status": "listo", "slides": ["x"], "created": "2"}, {"status": "listo", "slides": ["x"], "created": "1"},
             {"status": "publicado", "slides": ["x"], "created": "0"}, {"status": "listo", "slides": [], "created": "0"}]
    assert [p["created"] for p in lifecycle.queue(posts)] == ["1", "2"]


def test_publish_prompt_uses_post_sound(tmp_store):
    post = {"slides": ["data/posts/p/slides/01.png"], "deck": make_deck(), "sound": "Phantom", "sound_artist": "EsDeeKid"}
    config = store.load_config()
    config["music"]["sounds"] = [{"name": "Otro", "artist": "", "active": True}]
    prompt = tiktok.publish_prompt(post, config)
    assert "«Phantom» de EsDeeKid" in prompt and "Otro" not in prompt


def test_failed_publish_returns_to_queue_then_gives_up(tmp_store):
    post = ready_post()
    studio = tiktok.FakeStudio(uploads=[tiktok.TikTokError("Chrome no conectado")] * lifecycle.MAX_PUBLISH_ATTEMPTS)
    for attempt in range(1, lifecycle.MAX_PUBLISH_ATTEMPTS + 1):
        result = publisher.publish(post["id"], studio)
        assert result["failed_attempts"] == attempt and result["last_error"] == "Chrome no conectado"
        assert result["status"] == ("error" if attempt == lifecycle.MAX_PUBLISH_ATTEMPTS else "listo")
    assert studio.uploads == [(post["id"], False)] * lifecycle.MAX_PUBLISH_ATTEMPTS


def test_unconfirmed_publish_is_a_failure(tmp_store):
    post = ready_post()
    studio = tiktok.FakeStudio(uploads=[{"published": False, "message": "Pedía iniciar sesión."}])
    result = publisher.publish(post["id"], studio)
    assert result["status"] == "listo" and result["last_error"] == "No se publicó. Pedía iniciar sesión."


def scheduled_at_noon():
    config = store.load_config()
    config["worm"].update({"paused": False, "times": ["12:00"], "days": list(range(7))})
    store.save_config(config)
    return datetime(2026, 11, 25, 12, 0)


def test_tick_retries_a_failed_slot(tmp_store):
    noon = scheduled_at_noon()
    ready_post()
    studio = tiktok.FakeStudio(uploads=[tiktok.TikTokError("Chrome no conectado.")])
    automation.tick(noon, studio)
    state = automation.load_state()
    assert "2026-11-25 12:00" not in state["done_slots"]
    assert state["retries"]["2026-11-25 12:00"]["count"] == 1
    # Before the retry time nothing is published.
    assert automation.tick(noon + timedelta(minutes=5), studio).startswith("reintento")
    assert len(studio.uploads) == 1


def test_tick_publishes_after_two_failures(tmp_store):
    noon = scheduled_at_noon()
    post = ready_post()
    studio = tiktok.FakeStudio(uploads=[tiktok.TikTokError("Chrome no conectado."),
                                        {"published": False, "message": "No apareció el sonido."},
                                        {"url": "https://www.tiktok.com/@yo/photo/7"}])
    assert automation.tick(noon, studio) == "listo"
    assert store.load_post(post["id"])["failed_attempts"] == 1
    assert automation.tick(noon + automation.RETRY_EVERY, studio) == "listo"
    assert store.load_post(post["id"])["failed_attempts"] == 2
    assert automation.tick(noon + 2 * automation.RETRY_EVERY, studio) == "publicado"
    done = store.load_post(post["id"])
    assert done["status"] == "publicado" and done["failed_attempts"] == 0 and done["last_error"] is None
    assert done["tiktok_url"] == "https://www.tiktok.com/@yo/photo/7"
    assert [u[0] for u in studio.uploads] == [post["id"]] * 3
    assert automation.load_state()["done_slots"]["2026-11-25 12:00"] == post["id"]
    assert automation.tick(noon + 3 * automation.RETRY_EVERY, studio) != "publicado"  # the slot is done


def test_refresh_metrics_matches_rows_and_keeps_last_read_when_empty(tmp_store):
    post = ready_post()
    lifecycle.start_publishing(post["id"])
    lifecycle.published(post["id"], "https://www.tiktok.com/@yo/photo/1", "ok")
    row = {"description": "Primera línea", "url": "https://www.tiktok.com/@yo/photo/1", "date": "", "views": 50,
           "likes": 5, "comments": 1, "shares": 0}
    studio = tiktok.FakeStudio(metrics=[{"rows": [row]}, {"rows": [], "message": "Chrome no conectado"},
                                        tiktok.TikTokError("Claude devolvió un error")])
    assert publisher.refresh_metrics(studio)["matched"] == 1
    assert store.load_post(post["id"])["metrics"]["views"] == 50
    with pytest.raises(tiktok.TikTokError, match="Chrome no conectado"):
        publisher.refresh_metrics(studio)
    assert store.load_post(post["id"])["metrics"]["views"] == 50
    with pytest.raises(tiktok.TikTokError):
        publisher.refresh_metrics(studio)
    assert studio.metrics_reads == 3


def test_rehearsal_uploads_without_publishing(tmp_store):
    post = ready_post()
    studio = tiktok.FakeStudio(uploads=[{"sound_added": True, "message": "Todo bien."}])
    publisher.rehearse(post["id"], studio)
    after = store.load_post(post["id"])
    assert studio.uploads == [(post["id"], True)] and after["status"] == "listo"
    assert after["log"][-1]["message"] == "Ensayo terminado (con sonido). Todo bien."


# ---------- post lifecycle ----------

def ready_post(topic="Tema"):
    post = store.new_post(topic, {"slides": [], "caption": "Primera línea", "hashtags": []})
    return lifecycle.rendered(post["id"], ["x.png"], None, [])


def test_rendered_puts_drafts_in_the_queue_but_not_published_posts(tmp_store):
    post = ready_post()
    assert post["status"] == "listo" and lifecycle.queue(store.list_posts())[0]["id"] == post["id"]
    lifecycle.start_publishing(post["id"])
    lifecycle.published(post["id"], "https://www.tiktok.com/@yo/photo/1", "ok")
    again = lifecycle.rendered(post["id"], ["y.png"], None, [])
    assert again["status"] == "publicado" and again["slides"] == ["y.png"]
    assert lifecycle.queue(store.list_posts()) == []


def test_start_publishing_sets_or_keeps_the_sound(tmp_store):
    post = ready_post()
    started = lifecycle.start_publishing(post["id"], sound={"name": "Phantom", "artist": "EsDeeKid"}, reason="pedido")
    assert started["status"] == "publicando" and started["sound"] == "Phantom" and started["sound_artist"] == "EsDeeKid"
    again = lifecycle.start_publishing(post["id"])  # the background job, after the app chose the sound
    assert again["sound"] == "Phantom" and lifecycle.publishing(store.list_posts())[0]["id"] == post["id"]
    assert lifecycle.start_publishing(post["id"], sound=None)["sound"] is None


def test_published_clears_failures(tmp_store):
    post = ready_post()
    lifecycle.publish_failed(post["id"], "Chrome no conectado")
    lifecycle.start_publishing(post["id"])
    done = lifecycle.published(post["id"], "", "Listo")
    assert done["status"] == "publicado" and done["failed_attempts"] == 0 and done["last_error"] is None
    assert done["tiktok_url"] is None and done["published_at"]
    assert lifecycle.published_posts(store.list_posts())[0]["id"] == post["id"]


def test_requeue_starts_a_fresh_run_of_attempts(tmp_store):
    post = ready_post()
    for _ in range(lifecycle.MAX_PUBLISH_ATTEMPTS):
        lifecycle.publish_failed(post["id"], "Chrome no conectado")
    assert store.load_post(post["id"])["status"] == "error"
    back = lifecycle.requeue(post["id"], "Vuelta a la cola a mano")
    assert back["status"] == "listo" and back["failed_attempts"] == 0 and back["last_error"] is None
    # A fresh run: it takes the full number of failures again before it gives up.
    assert lifecycle.publish_failed(post["id"], "otra vez")["status"] == "listo"


def test_rendering_a_post_that_gave_up_requeues_it(tmp_store):
    post = ready_post()
    for _ in range(lifecycle.MAX_PUBLISH_ATTEMPTS):
        lifecycle.publish_failed(post["id"], "falló")
    again = lifecycle.rendered(post["id"], ["x.png"], None, [])
    assert again["status"] == "listo" and again["failed_attempts"] == 0


def test_invalid_transitions_are_rejected(tmp_store):
    post = ready_post()
    lifecycle.start_publishing(post["id"])
    with pytest.raises(lifecycle.TransitionError):
        lifecycle.requeue(post["id"])  # still publishing: mark it as an error first
    assert lifecycle.mark_error(post["id"], "Marcado como error a mano")["status"] == "error"
    assert lifecycle.to_review(store.list_posts())[0]["id"] == post["id"]
    lifecycle.published(post["id"], "u", "ok")  # it did go out after all
    for move in (lambda: lifecycle.requeue(post["id"]), lambda: lifecycle.mark_error(post["id"], "x"),
                 lambda: lifecycle.start_publishing(post["id"]), lambda: lifecycle.publish_failed(post["id"], "x")):
        with pytest.raises(lifecycle.TransitionError):
            move()
    assert store.load_post(post["id"])["status"] == "publicado"


def test_publish_without_slides_is_an_error(tmp_store):
    post = store.new_post("Tema", {"slides": [], "caption": "c", "hashtags": []})
    assert publisher.publish(post["id"])["status"] == "error"


def test_rehearsal_keeps_the_status(tmp_store):
    post = ready_post()
    assert lifecycle.start_rehearsal(post["id"])["rehearsing"] is True
    done = lifecycle.end_rehearsal(post["id"], "Ensayo terminado")
    assert done["rehearsing"] is False and done["status"] == "listo" and done["log"][-1]["message"] == "Ensayo terminado"

# ---------- background jobs ----------

DEAD_PID = 2**31 - 1  # no process has this id


def write_job(kind, **fields):
    store.write_json(jobs.path(kind), {"state": "running", "started": store.now(), "heartbeat": store.now(), **fields})


def test_job_that_never_ran_is_idle(tmp_store):
    assert jobs.status("metrics") == {"state": "idle"} and not jobs.running("create")


def test_metrics_job_records_done_then_error(tmp_store):
    studio = tiktok.FakeStudio(metrics=[{"rows": [{"description": "x", "url": "", "views": 1}], "message": "ok"},
                                        {"rows": [], "message": "Chrome no conectado"}])
    jobs.run("metrics", studio=studio)
    done = jobs.status("metrics")
    assert done["state"] == "done" and done["read"] == 1 and done["message"] == "ok" and done["finished"]
    with pytest.raises(tiktok.TikTokError):
        jobs.run("metrics", studio=studio)
    failed = jobs.status("metrics")
    assert failed["state"] == "error" and failed["message"] == "Chrome no conectado" and not failed.get("stale")


def test_publish_job_returns_the_post_and_records_its_status(tmp_store):
    post = ready_post()
    result = jobs.run("publish", post["id"], studio=tiktok.FakeStudio())
    assert result["status"] == "publicado"
    job = jobs.status("publish")
    assert job["state"] == "done" and job["post_id"] == post["id"] and job["status"] == "publicado"


def test_create_job_reports_progress_and_partial_failures(tmp_store, monkeypatch):
    seen = []
    outcomes = iter([ValueError("No hay fotos"), {"id": "p1", "topic": "Uno"}, {"id": "p2", "topic": "Dos"}])

    def fake_create_auto(report=None, finder=None):
        seen.append(jobs.status("create"))  # what the app sees while it runs
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(create, "create_auto", fake_create_auto)
    assert jobs.run("create", "3")["id"] == "p2"
    assert [(s["state"], s["total"], s["done"], s["failed"]) for s in seen] == [
        ("running", 3, 0, 0), ("running", 3, 0, 1), ("running", 3, 1, 1)]
    done = jobs.status("create")
    assert done["state"] == "done" and done["topics"] == ["Uno", "Dos"] and done["topic"] == "Dos"
    assert done["message"] == "No hay fotos"


def test_create_job_fails_when_no_video_was_made(tmp_store, monkeypatch):
    monkeypatch.setattr(create, "create_auto", lambda report=None, finder=None: (_ for _ in ()).throw(ValueError("Sin fotos")))
    with pytest.raises(RuntimeError):
        jobs.run("create", "2")
    job = jobs.status("create")
    assert job["state"] == "error" and job["message"] == "Sin fotos | Sin fotos" and job["failed"] == 2


def test_running_job_is_stale_when_its_process_is_gone(tmp_store):
    import os
    write_job("publish", pid=os.getpid())
    assert jobs.status("publish")["state"] == "running"
    write_job("publish", pid=DEAD_PID)
    job = jobs.status("publish")
    assert job["state"] == "error" and job["stale"] and job["message"] == jobs.STALE_MESSAGE


def test_launched_job_that_never_came_up_is_stale(tmp_store):
    write_job("create", pid=None)
    now = datetime.now().astimezone()
    assert jobs.status("create", now)["state"] == "running"  # still starting
    assert jobs.status("create", now + jobs.STARTUP_GRACE + timedelta(seconds=1))["state"] == "error"


def test_silent_job_is_stale_even_if_its_process_lives(tmp_store):
    import os
    write_job("metrics", pid=os.getpid())
    now = datetime.now().astimezone()
    assert jobs.running("metrics", now + jobs.MAX_SILENCE - timedelta(minutes=1))
    assert not jobs.running("metrics", now + jobs.MAX_SILENCE + timedelta(minutes=1))


def test_old_state_files_without_pid_or_heartbeat_are_understood(tmp_store):
    store.write_json(jobs.path("create"), {"state": "running", "started": "2026-01-01T10:00:00-03:00", "total": 1})
    assert jobs.status("create")["state"] == "error"


def test_start_refuses_a_job_that_is_already_running(tmp_store):
    import os
    write_job("metrics", pid=os.getpid())
    with pytest.raises(jobs.JobBusy):
        jobs.start("metrics")


def test_post_left_publishing_by_a_dead_job_goes_to_review(tmp_store):
    post = ready_post()
    lifecycle.start_publishing(post["id"])
    now = datetime.now().astimezone()
    assert jobs.release_stuck_publishing(now) == []  # it just started: its job may still be coming up
    import os
    write_job("publish", pid=os.getpid(), post_id=post["id"])
    later = now + jobs.STARTUP_GRACE + timedelta(minutes=1)
    assert jobs.release_stuck_publishing(later) == []  # its job is alive
    write_job("publish", pid=DEAD_PID, post_id=post["id"])
    released = jobs.release_stuck_publishing(later)
    assert [p["id"] for p in released] == [post["id"]]
    after = store.load_post(post["id"])
    assert after["status"] == "error" and lifecycle.to_review(store.list_posts())[0]["id"] == post["id"]


def test_post_that_may_be_on_tiktok_is_checked_before_publishing_again(tmp_store):
    config = store.load_config()
    post = ready_post()
    assert "Un intento anterior" not in tiktok.publish_prompt(store.load_post(post["id"]), config)
    # Its publish run was cut halfway, then you put it back in the queue by hand.
    lifecycle.start_publishing(post["id"])
    lifecycle.mark_error(post["id"], "El proceso que publicaba se cortó")
    back = lifecycle.requeue(post["id"])
    assert back["failed_attempts"] == 0
    assert "Un intento anterior" in tiktok.publish_prompt(back, config)
    assert "Un intento anterior" not in tiktok.publish_prompt(back, config, dry_run=True)
    done = lifecycle.published(post["id"], "https://www.tiktok.com/@yo/photo/1", "Listo")
    assert "Un intento anterior" not in tiktok.publish_prompt(done, config)


def test_running_job_keeps_reporting_while_it_works(tmp_store, monkeypatch):
    import threading
    monkeypatch.setattr(jobs, "HEARTBEAT_EVERY", timedelta(milliseconds=20))
    beats, release = [], threading.Event()

    class SlowStudio(tiktok.FakeStudio):
        def read_metrics(self, config):
            first = jobs.status("metrics")["heartbeat"]
            for _ in range(200):  # a long Chrome run that says nothing until it ends
                if jobs.status("metrics")["heartbeat"] != first:
                    beats.append(True)
                    break
                release.wait(0.02)
            return {"rows": [{"description": "x", "url": "", "views": 1}], "message": ""}

    jobs.run("metrics", studio=SlowStudio())
    assert beats, "the heartbeat didn't move while the job was working"
    assert jobs.status("metrics")["state"] == "done"


# ---------- the worm's state and activity ----------

def test_activity_log_is_newest_first_and_trimmed(tmp_store, monkeypatch):
    assert worm.recent() == []
    for i in range(5):
        worm.log(f"Hice {i}", post_id="p" if i == 4 else None)
    assert [e["message"] for e in worm.recent(2)] == ["Hice 4", "Hice 3"] and worm.recent(1)[0]["post_id"] == "p"
    monkeypatch.setattr(worm, "MAX_BYTES", 300)
    monkeypatch.setattr(worm, "KEEP_ENTRIES", 3)
    worm.log("Hice 5")
    assert [e["message"] for e in worm.recent()] == ["Hice 5", "Hice 4", "Hice 3"]


def test_worm_state_and_stages(tmp_store):
    assert worm.current()["state"] == "durmiendo" and worm.current()["problem"] is None
    worm.set_state("creando", stage="fotos")
    assert (worm.current()["state"], worm.current()["stage"]) == ("creando", "fotos")
    with pytest.raises(ValueError):
        worm.set_state("bailando")
    with pytest.raises(ValueError):
        worm.set_state("con_problema")  # only problem() puts it there
    assert worm.rest()["state"] == "pausado"  # a new install starts paused
    config = store.load_config()
    config["worm"]["paused"] = False
    store.save_config(config)
    assert worm.rest()["state"] == "durmiendo"


def test_a_problem_sticks_until_the_work_it_blocked_works(tmp_store):
    worm.problem("Abrí Chrome (con la extensión Claude in Chrome prendida).", needs="chrome")
    worm.problem("Abrí Chrome (con la extensión Claude in Chrome prendida).", needs="chrome")  # logged once
    assert worm.current()["state"] == "con_problema"
    assert [e["kind"] for e in worm.recent()] == ["problema"]
    worm.set_state("creando", stage="tema")  # it keeps working on what it can
    assert worm.current()["state"] == "creando" and worm.current()["problem"]["needs"] == "chrome"
    worm.set_state("durmiendo")
    assert worm.current()["state"] == "con_problema"
    worm.clear_problem("claude")  # making a video doesn't prove Chrome is back
    assert worm.current()["problem"] is not None
    worm.clear_problem("chrome")
    assert worm.current()["state"] == "durmiendo" and worm.current()["problem"] is None
    assert worm.recent(1)[0]["kind"] == "arreglado"


def test_blocking_errors_get_an_actionable_message():
    assert worm.blocking("Chrome no conectado.") == ("Abrí Chrome (con la extensión Claude in Chrome prendida).", "chrome")
    assert worm.blocking("Apareció un pedido de inicio de sesión de TikTok")[1] == "chrome"
    assert worm.blocking("Claude devolvió un error: Claude AI usage limit reached|1764000000")[1] == "claude"
    assert worm.blocking("No se encontró el CLI `claude` en el PATH. Instalá Claude Code e iniciá sesión.")[1] == "claude"
    assert worm.blocking("No apareció el sonido.") is None


def test_create_job_reports_its_stages_to_the_worm(fake_claude_and_render, monkeypatch):
    answers, _ = fake_claude_and_render
    answers[id(writer.TOPIC_SCHEMA)] = {"topic": "Marco Aurelio", "notes": ""}
    answers[id(writer.PHOTOS_SCHEMA)] = {"images": ["a.jpg", "b.jpg"]}
    stages = []
    real = worm.set_state
    monkeypatch.setattr(worm, "set_state", lambda state, **kw: stages.append((state, kw.get("stage"))) or real(state, **kw))
    post = jobs.run("create")
    assert stages[:5] == [("creando", "tema"), ("creando", "tema"), ("creando", "fotos"), ("creando", "texto"),
                          ("creando", "texto")]
    assert ("creando", "slides") in stages and worm.current()["state"] == "pausado"
    said = [e["message"] for e in reversed(worm.recent())]
    assert said == ["Elegí el tema «Marco Aurelio» con el formato «Carrusel clásico»", "Elegí 2 fotos de la biblioteca", "Escribí los textos de «Marco Aurelio»",
                    "Armé «Marco Aurelio» y quedó en la cola"]
    assert worm.recent(1)[0]["post_id"] == post["id"] and jobs.status("create")["stage"] == "slides"


def test_publish_job_with_chrome_closed_leaves_a_problem_that_a_publish_clears(tmp_store):
    scheduled_at_noon()  # not paused: a paused worm rests as «pausado», with the problem still recorded
    post = ready_post("Uno")
    jobs.run("publish", post["id"], studio=tiktok.FakeStudio(uploads=[tiktok.TikTokError("Chrome no conectado.")]))
    now = worm.current()
    assert now["state"] == "con_problema" and now["problem"]["message"].startswith("Abrí Chrome")
    lifecycle.start_publishing(post["id"])
    jobs.run("publish", post["id"], studio=tiktok.FakeStudio())
    assert worm.current()["problem"] is None
    assert [e["kind"] for e in worm.recent(3)] == ["arreglado", "publicado", "problema"]


def test_paused_tick_puts_the_worm_to_pause_and_next_step_says_what_comes(tmp_store):
    assert automation.tick(datetime(2026, 11, 25, 9, 0)) == "gusano en pausa"
    assert worm.current()["state"] == "pausado" and automation.next_step() is None
    scheduled_at_noon()
    assert automation.next_step(datetime(2026, 11, 25, 9, 0)) == {"at": "2026-11-25T12:00", "post_id": None, "topic": None}
    post = ready_post("Uno")
    assert automation.next_step(datetime(2026, 11, 25, 13, 0))["post_id"] == post["id"]



# ---------- photo sources ----------

def pin(number, description="", image=""):
    return {"pin_url": f"https://www.pinterest.com/pin/{number}/", "image_url": image, "description": description}


@pytest.fixture
def downloads(tmp_store):
    """A download that writes a small file named after the pin; links with «roto» fail. Calls go to .calls."""
    def download(url, pin_url=""):
        download.calls.append(url)
        if "roto" in url:
            raise pinterest.PinterestError("No pude descargar la imagen")
        return store.add_file(store.IMAGES, f"pin-{pinterest.pin_id(pin_url) or 'x'}.jpg", b"x", store.IMAGE_EXTENSIONS)

    download.calls = []
    return download


def photo_config(**photos_section):
    config = store.load_config()
    config["photos"].update(photos_section)
    config["carousel"]["slides"] = 3
    return config


def test_syncing_a_board_twice_never_downloads_a_pin_again(downloads):
    board = "https://www.pinterest.com/yo/deco/"
    config = photo_config(boards=[board])
    finder = pinterest.FakePinterest(boards={board: [pin(1, "cocina blanca"), pin(2), pin(1)]})
    download = downloads
    monday = datetime(2026, 11, 23, 10, 0)
    assert photos.sync_boards(config, finder, monday, download) == 2
    assert photos.sync_boards(config, finder, monday + timedelta(hours=3), download) == 0  # not due yet
    assert finder.board_reads == [board]
    finder.boards[board].append(pin(3))
    photos.save_index({**photos.load_index(), "boards": {board: {"last_sync": "2026-11-22T10:00:00-03:00"}}})
    assert photos.sync_boards(config, finder, monday, download) == 1
    assert sorted(p.name for p in store.list_images()) == ["pin-1.jpg", "pin-2.jpg", "pin-3.jpg"]
    assert len(downloads.calls) == 3
    assert photos.descriptions(["pin-1.jpg", "pin-2.jpg"]) == {"pin-1.jpg": "cocina blanca"}
    assert worm.recent(1)[0]["message"].endswith("bajé 1 fotos nuevas")


def test_a_board_that_fails_is_retried_and_the_others_go_on(downloads):
    good, bad = "https://www.pinterest.com/yo/a/", "https://www.pinterest.com/yo/b/"
    config = photo_config(boards=[bad, good])
    finder = pinterest.FakePinterest(boards={bad: pinterest.PinterestError("Captcha"),
                                             good: [pin(1), pin(2, image="https://i.pinimg.com/roto.jpg")]})
    now = datetime.now()
    assert photos.sync_boards(config, finder, now, downloads) == 2  # the pin page as fallback
    assert photos.boards_due(config, now + timedelta(minutes=10)) == []  # not on every pass
    assert photos.boards_due(config, now + photos.RETRY_EVERY + timedelta(minutes=1)) == [bad]
    assert any("No pude leer el tablero" in e["message"] for e in worm.recent())


def test_photos_come_from_the_search_when_it_is_on(downloads):
    finder = pinterest.FakePinterest(searches=[[pin(1), pin(2), pin(3)]])
    got = photos.photos_for("Baños chicos", "", photo_config(auto_search=True), finder, downloads)
    assert got == {"images": ["pin-1.jpg", "pin-2.jpg", "pin-3.jpg"], "said": "Busqué en Pinterest y bajé 3 fotos"}
    assert finder.searched == ["Baños chicos"]


def test_search_skips_pins_already_posted(downloads, monkeypatch):
    config = photo_config(auto_search=True)
    finder = pinterest.FakePinterest(searches=[[pin(1), pin(2), pin(3)], [pin(1), pin(2), pin(4), pin(5), pin(6)]])
    first = photos.photos_for("Séneca", "", config, finder, downloads)["images"]
    store.new_post("Séneca", {"slides": [{"type": "hook", "text": "x", "image": n} for n in first],
                              "caption": "", "hashtags": []})
    got = photos.photos_for("Séneca", "", config, finder, downloads)
    assert got["images"] == ["pin-4.jpg", "pin-5.jpg", "pin-6.jpg"]
    assert finder.avoided == [[], ["1", "2", "3"]]
    assert "no los elijas" in pinterest.search_prompt("Séneca", "", 3, ["1", "2"])
    assert "no los elijas" not in pinterest.search_prompt("Séneca", "", 3)


def test_browsing_opens_chrome_when_it_is_closed(monkeypatch):
    opened = []
    monkeypatch.setattr(llm, "chrome_path", lambda: "chrome.exe")
    monkeypatch.setattr(llm.subprocess, "Popen", lambda cmd, **kw: opened.append(cmd))
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm, "chrome_running", lambda: True)
    llm.open_chrome()
    assert opened == []
    monkeypatch.setattr(llm, "chrome_running", lambda: False)
    llm.open_chrome()
    assert opened == [["chrome.exe"]]


def test_failed_or_short_search_falls_back_to_the_library(downloads, monkeypatch):
    store.add_file(store.IMAGES, "living.jpg", b"x", store.IMAGE_EXTENSIONS)
    store.add_file(store.IMAGES, "bano.jpg", b"x", store.IMAGE_EXTENSIONS)
    monkeypatch.setattr(writer.llm, "ask", lambda system, prompt, schema, model=None: {"images": ["bano.jpg", "living.jpg"]})
    config = photo_config(auto_search=True)
    finder = pinterest.FakePinterest(searches=[pinterest.PinterestError("Chrome no conectado."), [pin(7)]])
    got = photos.photos_for("Baños", "", config, finder, downloads)
    assert got == {"images": ["bano.jpg", "living.jpg"], "said": "Elegí 2 fotos de la biblioteca"}
    assert "No pude buscar fotos en Pinterest" in worm.recent(1)[0]["message"]
    got = photos.photos_for("Baños", "", config, finder, downloads)
    assert got["images"] == ["pin-7.jpg", "bano.jpg", "living.jpg"]
    assert got["said"] == "Bajé 1 fotos de Pinterest y completé con 2 de la biblioteca"


def test_library_pick_prefers_unused_pictures_and_shows_descriptions(downloads, monkeypatch):
    for name in ("a.jpg", "b.jpg"):
        store.add_file(store.IMAGES, name, b"x", store.IMAGE_EXTENSIONS)
    photos.save_index({"photos": {"b.jpg": {"pin": None, "source": "", "description": "baño con plantas", "added": ""}},
                       "boards": {}})
    store.new_post("Viejo", {"slides": [{"type": "hook", "text": "x", "image": "a.jpg"}], "caption": "", "hashtags": []})
    asked = []
    monkeypatch.setattr(writer.llm, "ask", lambda system, prompt, schema, model=None: asked.append(prompt) or {"images": ["b.jpg"]})
    finder = pinterest.FakePinterest()
    assert photos.photos_for("Plantas", "", photo_config(), finder, downloads)["images"] == ["b.jpg"]
    assert finder.searched == []  # auto search off
    assert "- a.jpg (ya usada)" in asked[0] and "- b.jpg: baño con plantas" in asked[0] and "Preferí" in asked[0]


def test_no_pictures_anywhere_is_an_error(downloads):
    with pytest.raises(ValueError, match="No hay fotos"):
        photos.photos_for("x", "", photo_config(auto_search=True), pinterest.FakePinterest(), downloads)


def test_usage_lists_the_posts_of_each_picture():
    posts = [{"id": "p1", "deck": {"slides": [{"image": "a.jpg"}, {"image": "a.jpg"}, {"image": "b.jpg"}]}},
             {"id": "p2", "deck": {"slides": [{"image": "a.jpg"}]}}, {"id": "p3", "deck": None}]
    assert photos.usage(posts) == {"a.jpg": ["p1", "p2"], "b.jpg": ["p1"]}


def test_create_auto_with_search_on_needs_no_library(fake_claude_and_render, monkeypatch):
    answers, _ = fake_claude_and_render
    answers[id(writer.TOPIC_SCHEMA)] = {"topic": "Baños", "notes": ""}
    for f in store.list_images():
        f.unlink()
    config = store.load_config()
    config["photos"]["auto_search"] = True
    store.save_config(config)
    monkeypatch.setattr(pinterest, "save_from_url", lambda url, pin_url="": store.add_file(
        store.IMAGES, f"pin-{pinterest.pin_id(pin_url)}.jpg", b"x", store.IMAGE_EXTENSIONS))
    said = []
    post = create.create_auto(report=lambda stage, done=None: done and said.append(done),
                              finder=pinterest.FakePinterest(searches=[[pin(i) for i in range(1, 6)]]))
    assert [s["image"] for s in post["deck"]["slides"]][:2] == ["pin-1.jpg", "pin-2.jpg"]
    assert said[1] == "Busqué en Pinterest y bajé 5 fotos"



# ---------- the worm's pass, end to end ----------

@pytest.fixture
def running_worm(fake_claude_and_render):
    """A worm that isn't paused, with a 2-post buffer, a library of 3 pictures, no publishing times and no
    metrics; Claude (faked) always picks the topic «Tema» and the first pictures."""
    answers, asked = fake_claude_and_render
    answers[id(writer.TOPIC_SCHEMA)] = {"topic": "Tema", "notes": ""}
    answers[id(writer.PHOTOS_SCHEMA)] = {"images": ["a.jpg", "b.jpg"]}
    config = store.load_config()
    config["worm"].update(paused=False, buffer=2, times=[], metrics_every_hours=0)
    store.save_config(config)
    return asked


def test_the_worm_fills_its_buffer_alone_then_rests(running_worm):
    studio, finder = tiktok.FakeStudio(), pinterest.FakePinterest()
    now = datetime(2026, 11, 25, 9, 0)
    assert automation.tick(now, studio, finder) == "creado"
    assert automation.tick(now, studio, finder) == "creado"
    assert len(lifecycle.queue(store.list_posts())) == 2
    asked = len(running_worm)
    assert automation.tick(now, studio, finder) == "nada para hacer"
    assert len(running_worm) == asked and worm.current()["state"] == "durmiendo"
    assert [e["kind"] for e in worm.recent() if e["kind"] == "creado"] == ["creado", "creado"]


def test_publishing_comes_before_creating(running_worm):
    config = store.load_config()
    config["worm"]["times"] = ["12:00"]
    store.save_config(config)
    post = ready_post("Uno")  # 1 ready, buffer 2: it would also want to create
    studio = tiktok.FakeStudio()
    assert automation.tick(datetime(2026, 11, 25, 12, 5), studio, pinterest.FakePinterest()) == "publicado"
    assert studio.uploads == [(post["id"], False)] and running_worm == []
    assert automation.tick(datetime(2026, 11, 25, 12, 10), studio, pinterest.FakePinterest()) == "creado"


def test_a_paused_worm_does_nothing(running_worm):
    config = store.load_config()
    config["worm"]["paused"] = True
    store.save_config(config)
    assert automation.tick(datetime(2026, 11, 25, 9, 0), tiktok.FakeStudio(), pinterest.FakePinterest()) == "gusano en pausa"
    assert running_worm == [] and store.list_posts() == [] and worm.current()["state"] == "pausado"


def test_passes_never_overlap_but_a_dead_pass_lock_is_taken_over(running_worm):
    automation.LOCK.parent.mkdir(parents=True, exist_ok=True)
    automation.LOCK.write_text(json.dumps({"pid": os.getpid(), "at": store.now()}), encoding="utf-8")
    now = datetime(2026, 11, 25, 9, 0)
    assert automation.tick(now, tiktok.FakeStudio(), pinterest.FakePinterest()) == "hay otra pasada en curso"
    assert running_worm == []
    automation.LOCK.write_text(json.dumps({"pid": 999999, "at": store.now()}), encoding="utf-8")  # no such process
    assert automation.tick(now, tiktok.FakeStudio(), pinterest.FakePinterest()) == "creado"
    assert not automation.LOCK.exists()


def test_a_failed_creation_waits_and_the_pass_goes_on(running_worm):
    for f in store.list_images():
        f.unlink()
    board = "https://www.pinterest.com/yo/deco/"
    config = store.load_config()
    config["photos"]["boards"] = [board]
    store.save_config(config)
    finder = pinterest.FakePinterest(boards={board: pinterest.PinterestError("Captcha")})
    now = datetime.now()
    assert automation.tick(now, tiktok.FakeStudio(), finder) == "tableros"  # creating failed: no pictures
    assert automation.load_state()["create_retry_at"] and finder.board_reads == [board]
    assert any("No hay fotos" in e["message"] for e in worm.recent())
    assert automation.tick(now + timedelta(minutes=5), tiktok.FakeStudio(), finder) == "nada para hacer"
    store.add_file(store.IMAGES, "a.jpg", b"x", store.IMAGE_EXTENSIONS)
    store.add_file(store.IMAGES, "b.jpg", b"x", store.IMAGE_EXTENSIONS)
    assert automation.tick(now + automation.CREATE_RETRY, tiktok.FakeStudio(), finder) == "creado"
    assert "create_retry_at" not in automation.load_state()


def test_boards_sync_through_the_pass(running_worm, monkeypatch):
    for _ in range(2):
        ready_post()
    board = "https://www.pinterest.com/yo/deco/"
    config = store.load_config()
    config["photos"]["boards"] = [board]
    store.save_config(config)
    states = []
    real = worm.set_state
    monkeypatch.setattr(worm, "set_state", lambda state, **kw: states.append(state) or real(state, **kw))
    monkeypatch.setattr(pinterest, "save_from_url", lambda url, pin_url="": store.add_file(
        store.IMAGES, "pin-9.jpg", b"x", store.IMAGE_EXTENSIONS))
    finder = pinterest.FakePinterest(boards={board: [pin(9)]})
    assert automation.tick(datetime.now(), tiktok.FakeStudio(), finder) == "tableros"
    assert "buscando" in states and (store.IMAGES / "pin-9.jpg").exists()


def test_profiles_list_only_folders_with_a_session(tmp_path, monkeypatch):
    monkeypatch.setattr(llm.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(llm, "DEFAULT_PROFILE", tmp_path / ".claude")
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "a@x.com"}}), encoding="utf-8")
    (tmp_path / ".claude-trabajo").mkdir()
    (tmp_path / ".claude-trabajo" / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "b@x.com"}}), encoding="utf-8")
    (tmp_path / ".claude-vacio").mkdir()
    assert llm.profiles() == [{"path": str(tmp_path / ".claude"), "email": "a@x.com"},
                              {"path": str(tmp_path / ".claude-trabajo"), "email": "b@x.com"}]


def test_profile_env_sets_or_clears_the_config_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "DEFAULT_PROFILE", tmp_path / ".claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "C:/heredado")
    assert llm.profile_env("")["CLAUDE_CONFIG_DIR"] == "C:/heredado"
    assert llm.profile_env(str(tmp_path / ".claude-otra"))["CLAUDE_CONFIG_DIR"] == str(tmp_path / ".claude-otra")
    assert "CLAUDE_CONFIG_DIR" not in llm.profile_env(str(tmp_path / ".claude"))
