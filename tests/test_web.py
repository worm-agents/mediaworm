import pytest
from fastapi.testclient import TestClient

import create
import deck
import lifecycle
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
    assert client.get("/api/worm").json()["sentence"] == "Estoy armando un video nuevo: escribiendo los textos."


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
