"""Formatos (which one comes next, retiring them), learning them from trends on TikTok, and posts made with them."""

import json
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
import render  # noqa: E402
import render_formato  # noqa: E402
import store  # noqa: E402
import tendencias  # noqa: E402
import tiktok  # noqa: E402
import worm  # noqa: E402
import writer  # noqa: E402
from test_web import client  # noqa: E402,F401 - the app's fixture

NOW = datetime(2026, 12, 3, 10, 0)


def learned(name="Lista negra", created="2026-12-01T10:00:00-03:00", kind="video", images=0, **extra) -> dict:
    formato = {"id": formatos.new_id(name, NOW), "name": name, "builtin": False, "kind": kind, "size": "9:16",
               "duration": 8, "slides": 3, "images": {"count": images, "hint": "estatuas"},
               "description": "Texto blanco sobre negro", "idea": "una lista de reglas",
               "content_schema": {"type": "object", "properties": {"title": {"type": "string"}}},
               "example": {"title": "Ejemplo"}, "sound": None, "track": {"name": "", "artist": ""},
               "reference": {"url": "https://www.tiktok.com/@x/video/1", "author": "x", "views": 2_000_000,
                             "description": "5 reglas"}, "active": True, "retired": None, "created": created, **extra}
    formatos.save(formato)
    formatos.template_path(formato["id"]).write_text("<html><head></head><body></body></html>", encoding="utf-8")
    return formato


def post_with(formato_id: str, created: str) -> dict:
    return {"formato": formato_id, "created": created, "format": "carrusel"}


# ---------- which formato comes next ----------

def test_a_new_learned_formato_goes_first_then_the_least_recently_used(tmp_store):
    assert [f["id"] for f in formatos.load_all()] == ["carrusel", "frases"]
    old = learned("Viejo", created="2026-11-01T00:00:00")
    new = learned("Nuevo", created="2026-12-01T00:00:00")
    assert formatos.next_formato(formatos.load_all(), [])["id"] == new["id"]
    posts = [post_with(new["id"], "2026-12-02"), post_with(old["id"], "2026-11-30"), {"created": "2026-11-29"},
             {"created": "2026-11-28", "format": "video"}]
    # carrusel (a post from before formatos) and frases were used before the learned ones
    assert formatos.next_formato(formatos.load_all(), posts)["id"] == "frases"
    formatos.set_active("frases", False)
    assert formatos.next_formato(formatos.load_all(), posts)["id"] == "carrusel"


def test_with_nothing_active_it_falls_back_to_the_classic_carousel(tmp_store):
    formatos.set_active("carrusel", False)
    formatos.set_active("frases", False)
    assert formatos.next_formato(formatos.load_all(), [])["id"] == "carrusel"
    assert formatos.get("carrusel")["active"] is False


def test_a_learned_formato_retires_after_its_uses_and_builtins_never_do(tmp_store):
    formato = learned()
    posts = [post_with(formato["id"], f"2026-12-0{i}") for i in range(1, 3)]
    assert not formatos.retire_if_used_up(formato["id"], posts, 3)
    assert formatos.retire_if_used_up(formato["id"], posts + [post_with(formato["id"], "2026-12-03")], 3)
    assert formatos.get(formato["id"])["active"] is False and "3 posts" in formatos.get(formato["id"])["retired"]
    assert not formatos.retire_if_used_up("carrusel", [{"created": "x"}] * 9, 3)
    with pytest.raises(ValueError):
        formatos.delete("carrusel")
    formatos.delete(formato["id"])
    assert formatos.get(formato["id"]) is None


def test_trend_settings_are_normalized_and_the_old_mix_is_gone(tmp_store):
    store.CONFIG.write_text(json.dumps({"worm": {"video_mix": 40}, "trends": {
        "every_days": -1, "watch": "estoicismo\n @lifeprime \n\nestoicismo", "period": "siglo", "min_views": "x",
        "max_uses": 0}}), encoding="utf-8")
    config = store.load_config()
    assert "video_mix" not in config["worm"]
    assert config["trends"] == {"enabled": True, "every_days": 2.0, "watch": ["estoicismo", "@lifeprime"],
                                "period": "mes", "min_views": 100_000, "max_uses": 1, "copy_sound": True}
    assert config["models"]["designer"] == "opus"


# ---------- learning formatos from trends ----------

def video(n: int, shown: int = 500_000, faceless=True) -> dict:
    return {"url": f"https://www.tiktok.com/@a/video/{n}?lang=es", "author": "a", "shown": shown, "date": "1-12",
            "description": f"video {n}", "look": "texto sobre fotos", "faceless": faceless, "search": "estoicismo"}


def info(views: int, date="2026-11-28", duration=12) -> dict:
    return {"views": views, "likes": 1000, "date": date, "duration": duration, "track": "Phantom", "artist": "EsDeeKid",
            "author": "a"}


DESIGNED = {"replicable": True, "why": "es texto", "name": "Reglas en negro", "description": "Texto blanco",
            "idea": "lista de reglas", "kind": "carrusel", "size": "4:5", "duration": 12, "slides": 3, "image_count": 1,
            "image_hint": "estatuas", "content_schema": json.dumps({"type": "object", "properties": {
                "rules": {"type": "array", "items": {"type": "string"}}}}),
            "example_content": json.dumps({"rules": ["Uno", "Dos", "Tres"]}), "use_original_sound": True,
            "template": "<html><head></head><body><script>window.show = i => {}</script></body></html>"}


class Frames(tendencias.FakeFetcher):
    """A fetcher whose downloads give one frame, so Claude has something to look at."""

    def prepare(self, url, folder):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "01.jpg").write_bytes(b"jpg")
        return {"frames": [folder / "01.jpg"], "audio": None}


@pytest.fixture
def hunting(tmp_store, monkeypatch):
    """Trends on, Claude answering the design and the review, and the trial render faked."""
    config = store.load_config()
    config["trends"]["enabled"] = True
    store.save_config(config)
    asked = []

    def ask(system, prompt, schema, model=None, timeout=None, files_dir=None):
        asked.append((schema, prompt, files_dir))
        if schema is tendencias.REVIEW_SCHEMA:
            return {"ok": True, "problems": "", "template": ""}
        return dict(DESIGNED)

    def stills(formato, html, content, images, out_dir, brand="", link="", sound=None, kit=None):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "01.png").write_bytes(b"png")
        return [out_dir / "01.png"]

    monkeypatch.setattr(tendencias.llm, "ask", ask)
    monkeypatch.setattr(render_formato, "stills", stills)
    return asked


def test_a_hunt_studies_the_best_new_video_and_learns_a_formato(hunting):
    scout = tendencias.FakeScout([[video(1, 900_000), video(2, 50_000), video(3, 800_000, faceless=False)]])
    fetcher = Frames({"1": info(3_000_000), "2": info(40_000)})
    result = tendencias.hunt(store.load_config(), scout, fetcher, NOW)
    formato = result["formato"]
    assert formato["name"] == "Reglas en negro" and formato["active"] and formato["kind"] == "carrusel"
    assert formato["reference"]["views"] == 3_000_000 and formato["reference"]["url"] == "https://www.tiktok.com/@a/video/1"
    assert formato["track"] == {"name": "Phantom", "artist": "EsDeeKid"} and formato["sound"] is None  # a carousel
    assert formatos.template_path(formato["id"]).exists() and formatos.preview_files(formato["id"])
    assert result["studied"] == 1 and "Reglas en negro" in result["said"] and "3.000.000" in result["said"]
    state = tendencias.load_state()
    assert set(state["seen"]) == {"1", "2"} and state["seen"]["1"]["verdict"].startswith("aprendido")
    assert state["last_hunt"] == NOW.isoformat(timespec="seconds")
    assert "3.000.000 vistas" in hunting[0][1]  # the designer is told the real numbers
    # The next hunt doesn't look at the same videos again.
    tendencias.hunt(store.load_config(), tendencias.FakeScout([[video(1), video(2)]]), fetcher, NOW)
    assert fetcher.read == ["1", "2"]


def test_a_video_that_cannot_be_made_is_remembered_and_the_next_one_is_tried(hunting, monkeypatch):
    answers = iter([{**DESIGNED, "replicable": False, "why": "es una persona hablando"}, DESIGNED])
    monkeypatch.setattr(tendencias.llm, "ask", lambda system, prompt, schema, **kw:
                        {"ok": True, "problems": "", "template": ""} if schema is tendencias.REVIEW_SCHEMA else next(answers))
    fetcher = Frames({"1": info(5_000_000), "2": info(2_000_000)})
    result = tendencias.hunt(store.load_config(), tendencias.FakeScout([[video(1), video(2)]]), fetcher, NOW)
    seen = tendencias.load_state()["seen"]
    assert seen["1"]["verdict"] == "no se puede: es una persona hablando"
    assert result["formato"]["reference"]["url"].endswith("/2") and result["studied"] == 2


def test_a_video_that_cannot_be_downloaded_is_not_designed_blind(hunting):
    fetcher = tendencias.FakeFetcher({"1": info(5_000_000)}, prepared=RuntimeError("Unexpected response"))
    result = tendencias.hunt(store.load_config(), tendencias.FakeScout([[video(1)]]), fetcher, NOW)
    assert result["formato"] is None and hunting == []
    assert tendencias.load_state()["seen"]["1"]["verdict"].startswith("no se puede: no pude bajarlo")


def test_yt_dlp_is_tried_again_when_tiktok_answers_badly(monkeypatch):
    calls = []

    class Flaky:
        def __init__(self, options):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            calls.append(url)
            if len(calls) < 3:
                raise RuntimeError("Unexpected response from webpage request")
            return {"view_count": 7, "upload_date": "20261201"}

    import yt_dlp
    monkeypatch.setattr(yt_dlp, "YoutubeDL", Flaky)
    monkeypatch.setattr(tendencias.YtDlp, "PAUSE", 0)
    data, _ = tendencias.YtDlp()._extract("https://www.tiktok.com/@a/video/1", False)
    assert data["view_count"] == 7 and len(calls) == 3


def test_old_or_small_videos_are_not_studied(hunting):
    fetcher = tendencias.FakeFetcher({"1": info(5_000_000, date="2026-09-01"), "2": info(90_000),
                                      "3": info(5_000_000, duration=300)})
    result = tendencias.hunt(store.load_config(), tendencias.FakeScout([[video(1), video(2), video(3)]]), fetcher, NOW)
    assert result["formato"] is None and result["studied"] == 0 and hunting == []
    assert "ninguno con 100.000 vistas" in result["said"]


def test_hunting_is_due_every_few_days_unless_off_or_with_formatos_waiting(hunting):
    config = store.load_config()
    assert tendencias.due(config, NOW)
    tendencias.save_state({"last_hunt": "2026-12-02T10:00:00", "seen": {}})
    assert not tendencias.due(config, NOW)
    assert tendencias.due(config, datetime(2026, 12, 4, 11, 0))
    tendencias.save_state({"last_try": "2026-12-03T08:00:00", "seen": {}})  # a failed hunt waits RETRY_EVERY
    assert not tendencias.due(config, NOW)
    tendencias.save_state({"seen": {}})
    for i in range(tendencias.MAX_UNUSED):
        learned(f"F{i}")
    assert not tendencias.due(config, NOW)
    config["trends"]["enabled"] = False
    assert not tendencias.due(config, datetime(2027, 1, 1))


def test_the_pass_hunts_when_the_queue_is_full_and_it_is_due(hunting):
    config = store.load_config()
    config["worm"].update(paused=False, buffer=1, times=[], metrics_every_hours=0)
    store.save_config(config)
    post = store.new_post("Listo", {"slides": [], "caption": "x", "hashtags": []})
    lifecycle.rendered(post["id"], ["a.png"], None, [])
    scout = tendencias.FakeScout([tendencias.TrendError("Chrome no conectado.")])
    assert automation.tick(NOW, tiktok.FakeStudio(), scout=scout) == "tendencias"
    assert jobs.status("hunt")["state"] == "error" and worm.current()["problem"]["needs"] == "chrome"
    assert automation.tick(NOW, tiktok.FakeStudio(), scout=scout) == "nada para hacer"  # waits RETRY_EVERY
    assert scout.calls == 1


def test_the_design_must_hold_together():
    with pytest.raises(tendencias.NotReplicable):
        tendencias.build_formato({**DESIGNED, "replicable": False}, {})
    with pytest.raises(ValueError, match="JSON"):
        tendencias.build_formato({**DESIGNED, "content_schema": "{no"}, {})
    formato, _ = tendencias.build_formato({**DESIGNED, "size": "2:1", "image_count": 50, "duration": 300}, {})
    assert formato["size"] == "9:16" and formato["images"]["count"] == formatos.MAX_IMAGES
    assert formato["duration"] == formatos.MAX_SECONDS


# ---------- posts of a learned formato ----------

def test_the_worm_makes_a_post_with_a_new_formato_inspired_by_its_original(fake_claude_and_render, monkeypatch):
    answers, asked = fake_claude_and_render
    formato = learned(kind="carrusel", images=2)
    answers[id(writer.TOPIC_SCHEMA)] = {"topic": "Las reglas de Epicteto", "notes": "duro"}
    answers[id(writer.PHOTOS_SCHEMA)] = {"images": ["a.jpg", "b.jpg"]}
    written = {"content": {"title": "Regla uno"}, "caption": "¿Cuál cumplís?", "hashtags": ["estoicismo"]}
    real_ask = writer.llm.ask
    monkeypatch.setattr(writer.llm, "ask", lambda system, prompt, schema, model=None:
                        (asked.append(prompt) or written) if system == writer.FORMATO_SYSTEM else real_ask(system, prompt, schema, model))
    rendered = []
    monkeypatch.setattr(render_formato, "render_post", lambda post_id: rendered.append(post_id) or
                        lifecycle.rendered(post_id, ["data/posts/x/slides/01.png"], None, []))
    post = create.create_auto()
    assert post["formato"] == formato["id"] and post["format"] == "carrusel" and rendered == [post["id"]]
    assert post["deck"] == {"content": {"title": "Regla uno"}, "images": ["a.jpg", "b.jpg"],
                            "caption": "¿Cuál cumplís?", "hashtags": ["#estoicismo"]}
    topic_prompt = next(p for p in asked if "Elegí el tema" in p)
    assert "Lista negra" in topic_prompt and "una lista de reglas" in topic_prompt
    assert "Fotos: estatuas" in next(p for p in asked if "Fotos disponibles" in p)
    assert '"title": "Ejemplo"' in asked[-1]  # the writer sees the example's shape
    edited = create.edit_texts(post["id"], [], "Otra", "#a", content={"title": "Editado"})
    assert edited["deck"]["content"] == {"title": "Editado"} and edited["deck"]["images"] == ["a.jpg", "b.jpg"]


def test_a_carousel_of_a_learned_formato_goes_out_with_the_original_sound(tmp_store):
    config = store.load_config()
    config["music"]["sounds"] = [{"name": "Mío", "artist": "", "active": True}]
    with_track = learned(kind="carrusel", track={"name": "Phantom", "artist": "EsDeeKid"})
    original = learned("Otro", kind="carrusel", track={"name": "sonido original - x", "artist": "x"})
    assert automation.sound_for({"formato": with_track["id"]}, config, []) == {"name": "Phantom", "artist": "EsDeeKid"}
    assert automation.sound_for({"formato": original["id"]}, config, [])["name"] == "Mío"
    assert automation.sound_for({"formato": original["id"], "format": "video"}, config, []) is None


# ---------- drawing a plantilla ----------

TEMPLATE = """<!doctype html><html><head><style>body{margin:0;background:#000;color:#fff}</style></head>
<body><h1 id="t"></h1><script>
window.seek = (t) => { document.getElementById('t').textContent = DATA.content.title + ' ' + Math.floor(t); };
</script></body></html>"""


def test_a_plantilla_gets_its_data_and_draws_each_moment(tmp_path):
    formato = {"kind": "video", "size": "1:1", "duration": 8, "sound": None}
    html = render_formato.page_html(TEMPLATE, {"content": {"title": "</script>hola"}})
    assert html.index("window.DATA") < html.index("window.seek") and "<\\/script>hola" in html
    files = render_formato.stills(formato, TEMPLATE, {"title": "Hola"}, [], tmp_path / "s")
    assert len(files) == render_formato.STILLS and len({f.read_bytes() for f in files}) == render_formato.STILLS


def test_a_broken_plantilla_is_caught(tmp_path):
    formato = {"kind": "video", "size": "9:16", "duration": 6, "sound": None}
    with pytest.raises(render.RenderError, match="window.seek"):
        render_formato.stills(formato, "<html><body>nada</body></html>", {}, [], tmp_path / "a")
    with pytest.raises(render.RenderError, match="falló"):
        render_formato.stills(formato, "<html><script>window.seek = t => { x.y = 1 }</script></html>", {}, [],
                              tmp_path / "b")
    with pytest.raises(render.RenderError, match="lo mismo"):
        render_formato.stills(formato, "<html><script>window.seek = t => {}</script></html>", {}, [], tmp_path / "c")


def test_a_video_lasts_what_it_asks_within_its_own_sound():
    assert render_formato.duration({"duration": 20, "sound": "tt-1"}, {"duration": 12.5}) == 12.5
    assert render_formato.duration({"duration": 20, "sound": None}, {"duration": 12.5}) == 20
    assert render_formato.duration({"duration": 99}, None) == formatos.MAX_SECONDS


# ---------- the app ----------

def test_the_app_lists_toggles_and_deletes_formatos_and_starts_a_hunt(client, monkeypatch):
    formato = learned()
    data = client.get("/api/formatos").json()
    assert [f["id"] for f in data["formatos"]] == ["carrusel", "frases", formato["id"]]
    assert data["next"] == formato["id"] and data["trends"]["enabled"] is False
    data = client.put(f"/api/formatos/{formato['id']}", json={"active": False}).json()
    assert data["formatos"][2]["active"] is False and data["next"] == "carrusel"
    assert client.put("/api/formatos/nada", json={"active": True}).status_code == 404
    started = []
    monkeypatch.setattr(jobs, "start", lambda kind, *a: started.append(kind))
    client.post("/api/formatos/hunt")
    assert started == ["hunt"]
    assert client.delete("/api/formatos/carrusel").status_code == 422
    client.delete(f"/api/formatos/{formato['id']}")
    assert [f["id"] for f in client.get("/api/formatos").json()["formatos"]] == ["carrusel", "frases"]
