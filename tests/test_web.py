import pytest
from fastapi.testclient import TestClient

import automation
import create
import deck
import jobs
import lifecycle
import llm
import photos
import pinterest
import store
import web
import worm
import writer


@pytest.fixture
def client(fake_claude_and_render, monkeypatch):
    monkeypatch.setattr(web, "_task_installed", lambda: True)  # don't ask Windows
    return TestClient(web.app)


def made_post(topic="Cocinas chicas"):
    """A real post, written by the faked Claude and rendered by the faked renderer, in the queue."""
    return create.create(topic, ["a.jpg", "b.jpg"], "con humor")


def unpause(times=("12:00",)):
    config = store.load_config()
    config["worm"].update(paused=False, times=list(times))
    store.save_config(config)


def test_the_page_and_its_files_are_served(client):
    assert "MediaWorm" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


def test_the_worm_says_what_it_does_and_shows_its_knobs(client):
    data = client.get("/api/worm").json()
    assert data["state"]["state"] == "durmiendo" and data["knobs"]["paused"] is True
    assert data["sentence"].startswith("Estoy durmiendo") and data["next"] is None
    worm.set_state("creando", stage="texto")
    assert client.get("/api/worm").json()["sentence"] == "Estoy armando un post nuevo: escribiendo los textos."


def test_pause_and_resume(client):
    assert client.post("/api/worm/pause", json={"paused": False}).json() == {"paused": False}
    assert store.load_config()["worm"]["paused"] is False
    assert client.post("/api/worm/pause", json={"paused": True}).json() == {"paused": True}
    assert worm.current()["state"] == "pausado"
    assert [e["message"] for e in worm.recent(2)] == ["Me pusiste en pausa", "Me reanudaste: sigo con lo mío"]


def test_knobs_are_saved_normalized(client):
    knobs = client.put("/api/worm/knobs", json={"times": ["19:00", "9:30"], "days": [0, 6], "rumbo": " baños ",
                                                "buffer": 0}).json()
    assert knobs == {"paused": True, "times": ["09:30", "19:00"], "days": [0, 6], "rumbo": "baños", "buffer": 1}
    assert store.load_config()["worm"]["times"] == ["09:30", "19:00"]
    client.put("/api/worm/knobs", json={"rumbo": "cocinas"})  # only what's sent changes
    assert store.load_config()["worm"]["times"] == ["09:30", "19:00"]


def test_timeline_shows_the_queue_with_times_and_what_is_being_made(client):
    first, second = made_post("Uno"), made_post("Dos")
    store.update_post(first["id"], created="2026-11-01T10:00:00-03:00")  # the queue goes oldest first
    unpause()
    worm.set_state("creando", stage="fotos")
    data = client.get("/api/timeline").json()
    assert [p["id"] for p in data["queue"]] == [first["id"], second["id"]]
    assert all(p["slot"] and p["slot"].endswith("12:00") for p in data["queue"])
    assert data["queue"][0]["thumb"].startswith(f"/media/posts/{first['id']}/")
    assert data["creating"]["stage"] == "fotos" and data["published"] == [] and data["review"] == []


def test_see_and_edit_a_post_renders_it_again(client):
    post = made_post()
    seen = client.get(f"/api/posts/{post['id']}").json()
    assert seen["editable"] and len(seen["slides"]) == len(seen["deck"]["slides"])
    slides = [{"text": "Nuevo *gancho*"}] + [{"title": "T", "body": "B"}] * (len(seen["deck"]["slides"]) - 1)
    edited = client.put(f"/api/posts/{post['id']}", json={"slides": slides, "caption": "¿Y vos?",
                                                          "hashtags": "deco #casa"}).json()
    assert edited["deck"]["slides"][0]["text"] == "Nuevo *gancho*" and edited["deck"]["hashtags"] == ["#deco", "#casa"]
    assert edited["deck"]["slides"][0]["image"] == "a.jpg" and edited["status"] == "listo"
    assert worm.recent(1)[0]["message"] == "Editaste los textos de «Cocinas chicas»"


def test_an_edit_that_does_not_fit_is_refused(client):
    post = made_post()
    n = len(store.load_post(post["id"])["deck"]["slides"])
    too_long = [{"text": "x" * (deck.LIMITS["hook"] + 1)}] + [{"title": "T"}] * (n - 1)
    answer = client.put(f"/api/posts/{post['id']}", json={"slides": too_long, "caption": "", "hashtags": []})
    assert answer.status_code == 422 and "Slide 1" in answer.json()["detail"]
    assert client.put(f"/api/posts/{post['id']}", json={"slides": [], "caption": ""}).status_code == 422


def test_redo_writes_the_post_again_with_the_same_pictures_and_angle(client, fake_claude_and_render):
    answers, asked = fake_claude_and_render
    post = made_post()
    answers[id(writer.SCHEMA)] = {**answers[id(writer.SCHEMA)], "hook": "Otro gancho"}
    redone = client.post(f"/api/posts/{post['id']}/redo").json()
    assert redone["deck"]["slides"][0]["text"] == "Otro gancho" and redone["status"] == "listo"
    assert "con humor" in asked[-1] and redone["deck"]["slides"][1]["image"] == "b.jpg"


def test_discard_deletes_but_never_a_published_post(client):
    post, gone = made_post("Publicado"), made_post("Descartable")
    lifecycle.published(post["id"], "https://www.tiktok.com/@yo/photo/1", "ok")
    assert client.delete(f"/api/posts/{post['id']}").status_code == 409
    assert client.delete(f"/api/posts/{gone['id']}").json() == {"deleted": gone["id"]}
    assert store.load_post(gone["id"]) is None
    assert client.delete("/api/posts/no-existe").status_code == 404
    assert "Descartaste «Descartable»" in worm.recent(1)[0]["message"]


def test_add_one_of_mine(client):
    answer = client.post("/api/posts", json={"topic": " Mi tema ", "images": ["c.jpg", "a.jpg"], "notes": ""})
    post = answer.json()
    assert post["topic"] == "Mi tema" and post["status"] == "listo" and post["deck"]["slides"][0]["image"] == "c.jpg"
    assert worm.recent(1)[0]["message"] == "Metiste «Mi tema» en la cola"
    assert client.post("/api/posts", json={"topic": "x", "images": ["inventada.jpg"]}).status_code == 422
    assert client.post("/api/posts", json={"topic": " ", "images": ["a.jpg"]}).status_code == 422


def test_library_lists_which_posts_used_each_picture(client):
    post = made_post()
    images = {i["name"]: i for i in client.get("/api/images").json()}
    assert images["a.jpg"]["used_in"] == [post["id"]] and images["c.jpg"]["used_in"] == []
    assert client.get(images["c.jpg"]["url"]).status_code == 200


def test_files_cannot_escape_their_folders(client):
    post = made_post()
    assert client.get(client.get(f"/api/posts/{post['id']}").json()["slides"][0]).status_code == 200
    assert client.get("/media/imagenes/..%2F..%2Fconfig.json").status_code == 404
    assert client.get("/media/posts/..%2Fx/01.png").status_code == 404


def test_activity_is_newest_first(client):
    worm.log("Uno")
    worm.log("Dos")
    assert [e["message"] for e in client.get("/api/activity?n=2").json()] == ["Dos", "Uno"]


# ---------- Resultados ----------

def test_results_add_up_the_last_read_and_list_every_post(client):
    post = made_post()
    lifecycle.published(post["id"], "https://www.tiktok.com/@yo/photo/1", "ok")
    store.update_post(post["id"], published_at="2026-11-01T10:00:00-03:00")  # before the read: already in it
    # As TikTok Studio lists them: newest first, dates as it shows them.
    store.record_metrics_snapshot([{"date": "Nov 21, 9:05 PM", "description": "b", "views": 300, "likes": 0, "comments": 0},
                                   {"date": "Dec 30, 2025", "description": "a", "views": 100, "likes": 8, "comments": 2}])
    data = client.get("/api/results").json()
    totals = data["totals"]
    assert totals["views"] == 400 and totals["views_per_post"] == 200 and totals["likes"] == 8
    assert totals["engagement"] == 2.5 and totals["published"] == 2
    assert [(r["date"], r["views"]) for r in data["per_post"]] == [("2025-12-30T00:00", 100), ("2026-11-21T21:05", 300)]
    assert data["posts"][0]["id"] == post["id"] and data["job"]["state"] == "idle"


def test_results_without_a_read_say_so(client):
    data = client.get("/api/results").json()
    assert data["read_at"] is None and data["totals"]["views"] is None and data["posts"] == []


def test_refresh_metrics_starts_the_job_once(client, monkeypatch):
    started = []
    monkeypatch.setattr(jobs, "start", lambda kind, *a: started.append(kind))
    assert client.post("/api/metrics/refresh").json() == {"started": True} and started == ["metrics"]

    def busy(kind, *a):
        raise jobs.JobBusy("ya")
    monkeypatch.setattr(jobs, "start", busy)
    assert client.post("/api/metrics/refresh").status_code == 409


# ---------- Fotos ----------

def test_upload_and_delete_pictures(client):
    answer = client.post("/api/images/upload?name=Mi Foto.JPEG", content=b"jpg-bytes")
    assert answer.json() == {"name": "mi-foto.jpg"} and (store.IMAGES / "mi-foto.jpg").read_bytes() == b"jpg-bytes"
    assert client.post("/api/images/upload?name=virus.exe", content=b"x").status_code == 422
    assert client.post("/api/images/upload?name=vacia.jpg", content=b"").status_code == 422
    assert client.delete("/api/images/mi-foto.jpg").json() == {"deleted": "mi-foto.jpg"}
    assert client.delete("/api/images/mi-foto.jpg").status_code == 404


def test_a_picture_a_waiting_post_uses_cannot_be_deleted(client):
    post = made_post()
    assert client.delete("/api/images/a.jpg").status_code == 409
    lifecycle.published(post["id"], "https://www.tiktok.com/@yo/photo/1", "ok")
    assert client.delete("/api/images/a.jpg").status_code == 200


def test_pinterest_links_are_saved_and_marked_as_such(client, monkeypatch):
    def download(url, pin_url=""):
        if "mala" in url:
            raise pinterest.PinterestError("no encontré la foto")
        return store.add_file(store.IMAGES, "pin-123.jpg", b"x", store.IMAGE_EXTENSIONS)
    monkeypatch.setattr(pinterest, "save_from_url", download)
    links = ["https://www.pinterest.com/pin/123/", " ", "https://pin.it/mala"]
    results = client.post("/api/images/links", json={"links": links}).json()
    assert results == [{"link": "https://www.pinterest.com/pin/123/", "name": "pin-123.jpg"},
                       {"link": "https://pin.it/mala", "error": "no encontré la foto"}]
    image = {i["name"]: i for i in client.get("/api/images").json()}["pin-123.jpg"]
    assert image["source"] == "link" and image["pin"] == "123"
    client.delete("/api/images/pin-123.jpg")
    assert "pin-123.jpg" not in photos.load_index()["photos"]


def test_boards_and_auto_search(client):
    url = "https://www.pinterest.com/yo/cocinas/"
    assert client.post("/api/photos/boards", json={"url": "https://example.com/x"}).status_code == 422
    data = client.post("/api/photos/boards", json={"url": url}).json()
    assert data["boards"] == [{"url": url, "last_sync": None, "last_try": None}]
    client.post("/api/photos/boards", json={"url": url})  # no duplicates
    assert store.load_config()["photos"]["boards"] == [url]
    assert client.put("/api/photos", json={"auto_search": True}).json()["auto_search"] is True
    assert store.load_config()["photos"]["boards"] == [url]  # only what's sent changes

    index = photos.load_index()
    index["boards"][url] = {"last_sync": store.now(), "last_try": store.now()}
    photos.save_index(index)
    assert photos.boards_due(store.load_config()) == []
    client.post("/api/photos/sync")
    assert photos.boards_due(store.load_config()) == [url]  # the next pass reads it

    assert client.delete("/api/photos/boards", params={"url": url}).json()["boards"] == []
    assert client.delete("/api/photos/boards", params={"url": url}).status_code == 404
    assert client.post("/api/photos/sync").status_code == 422


# ---------- Ajustes ----------

def test_settings_change_only_what_is_sent_normalized(client):
    data = client.get("/api/settings").json()
    assert data["models"]["writer"] == "sonnet" and data["worm"]["pass_every_minutes"] == 5
    data = client.put("/api/settings", json={
        "account": {"tiktok_handle": " @yo ", "niche": "deco"},
        "carousel": {"slides": 99, "fixed_hashtags": "deco, #casa", "closing": {"enabled": True, "brand": "Mía"}},
        "music": {"sounds": [{"name": "Tema", "artist": ""}, {"name": " "}], "rotation": "random"},
        "publishing": {"visibility": "self", "allow_comments": False},
        "models": {"writer": "opus", "browser": "gpt"},
        "worm": {"metrics_every_hours": 6},
    }).json()
    assert data["account"]["tiktok_handle"] == "@yo" and data["account"]["tone"]  # the tone wasn't touched
    assert data["carousel"]["slides"] == 10 and data["carousel"]["fixed_hashtags"] == ["#deco", "#casa"]
    assert data["carousel"]["closing"] == {"enabled": True, "brand": "Mía", "link": ""}
    assert data["music"]["sounds"] == [{"name": "Tema", "artist": "", "active": True}]
    assert data["publishing"] == {"visibility": "self", "allow_comments": False}
    assert data["models"] == {"writer": "opus", "browser": "sonnet", "designer": "opus", "claude_profile": ""}
    config = store.load_config()
    assert config["worm"]["metrics_every_hours"] == 6 and config["worm"]["times"]  # the knobs weren't touched
    assert client.put("/api/settings", json={"music": {"mp3": "no-existe.mp3"}}).status_code == 422
    assert client.put("/api/settings", json={"worm": {"pass_every_minutes": 0}}).status_code == 422


def test_a_new_pass_frequency_reinstalls_the_task(client, monkeypatch):
    installed = []
    monkeypatch.setattr(automation, "install_task",
                        lambda: installed.append(store.load_config()["worm"]["pass_every_minutes"]))
    client.put("/api/settings", json={"worm": {"pass_every_minutes": 5}})
    assert installed == []  # same as before
    client.put("/api/settings", json={"worm": {"pass_every_minutes": 15}})
    assert installed == [15]


def test_music_upload_and_choosing_it(client):
    assert client.post("/api/music/upload?name=Cancion.mp3", content=b"mp3").json() == {"name": "cancion.mp3"}
    data = client.put("/api/settings", json={"music": {"mode": "mp3", "mp3": "cancion.mp3"}}).json()
    assert data["music"]["mp3"] == "cancion.mp3" and data["options"]["mp3"] == ["cancion.mp3"]


def test_task_install_and_uninstall(client, monkeypatch):
    calls = []
    monkeypatch.setattr(automation, "install_task", lambda: calls.append("in") or "ok")
    monkeypatch.setattr(automation, "uninstall_task", lambda: calls.append("out"))
    assert client.post("/api/task").json()["installed"] is True
    assert client.delete("/api/task").json() == {"installed": False} and calls == ["in", "out"]


def test_a_post_to_review_goes_back_to_the_queue(client, monkeypatch):
    post = made_post()
    lifecycle.mark_error(post["id"], "falló")
    monkeypatch.setattr(web.render, "render_post", lambda post_id: None)
    assert client.post(f"/api/posts/{post['id']}/requeue").json()["status"] == "listo"
    assert client.post(f"/api/posts/{post['id']}/mark-error").json()["status"] == "error"
    assert client.post("/api/posts/no-existe/mark-error").status_code == 404


def test_publish_now_starts_publishing_without_waiting_for_a_time(client, monkeypatch):
    post = made_post()
    started = []
    monkeypatch.setattr(jobs, "start", lambda kind, *a: started.append((kind, *a)))
    data = client.post(f"/api/posts/{post['id']}/publish-now").json()
    assert data["status"] == "publicando" and started == [("publish", post["id"])]
    assert worm.recent(1)[0]["message"] == "Me pediste subir ya «Cocinas chicas»"
    # Only one at a time, and never one that is already going out.
    other = made_post("Baños chicos")
    assert client.post(f"/api/posts/{other['id']}/publish-now").status_code == 409
    assert client.post(f"/api/posts/{post['id']}/publish-now").status_code == 409


def test_publish_now_takes_a_post_that_failed_but_not_a_draft(client, monkeypatch):
    monkeypatch.setattr(jobs, "start", lambda kind, *a: None)
    failed = made_post()
    lifecycle.mark_error(failed["id"], "falló")
    assert client.post(f"/api/posts/{failed['id']}/publish-now").json()["status"] == "publicando"
    lifecycle.published(failed["id"], None, "ok")
    draft = made_post("Baños chicos")
    store.update_post(draft["id"], status="borrador", slides=[], log_message="sin render")
    assert client.post(f"/api/posts/{draft['id']}/publish-now").status_code == 422
    assert client.post("/api/posts/no-existe/publish-now").status_code == 404


def test_the_claude_account_must_be_a_profile_with_a_session(client, monkeypatch):
    monkeypatch.setattr(llm, "profiles", lambda: [{"path": "C:/u/.claude-personal", "email": "yo@x.com"}])
    monkeypatch.setattr(llm, "profile_email", lambda folder: "yo@x.com")
    assert client.get("/api/settings").json()["options"]["profiles"] == [{"path": "C:/u/.claude-personal", "email": "yo@x.com"}]
    assert client.put("/api/settings", json={"models": {"claude_profile": "C:/u/.claude-otra"}}).status_code == 422
    data = client.put("/api/settings", json={"models": {"claude_profile": " C:/u/.claude-personal "}}).json()
    assert data["models"]["claude_profile"] == "C:/u/.claude-personal"
    assert client.put("/api/settings", json={"models": {"claude_profile": ""}}).json()["models"]["claude_profile"] == ""


def test_the_app_restarts_or_stops_from_the_page(client, monkeypatch):
    started, exits = [], []
    monkeypatch.setattr(web.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    monkeypatch.setattr(web, "_exit_soon", lambda: exits.append(True))
    assert client.post("/api/server/restart").json() == {"restarting": True}
    assert started[0][-1].endswith("launcher.pyw") and exits == [True]
    assert client.post("/api/server/stop").json() == {"stopped": True}
    assert len(started) == 1 and exits == [True, True]


def test_the_browser_always_checks_for_new_code(client):
    for path in ("/", "/static/screens.js", "/api/settings"):
        assert client.get(path).headers["cache-control"] == "no-cache"


def test_add_a_video_of_mine_and_watch_it(client, monkeypatch, tmp_store):
    import test_video
    monkeypatch.setattr(store, "SOUNDS", tmp_store / "data" / "sonidos")
    test_video.fake_video_render(monkeypatch)
    answers = {"hook": "Salí de ahí", "phrases": [{"text": "Hacelo.", "estilo": "foco"}], "caption": "¿Y?", "hashtags": []}
    monkeypatch.setattr(writer.llm, "ask", lambda *a, **k: answers)
    post = client.post("/api/posts", json={"topic": "Mío", "images": ["b.jpg"], "format": "video"}).json()
    assert post["format"] == "video" and post["deck"]["scenes"][1]["image"] == "b.jpg"
    assert client.get(post["video"]).status_code == 200
    assert client.get("/api/timeline").json()["queue"][0]["format"] == "video"
    assert client.post("/api/posts", json={"topic": "x", "images": ["a.jpg"], "formato": "reel"}).status_code == 422
