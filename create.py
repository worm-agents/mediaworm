"""Creating a carousel in one step: Claude writes the text, the post is saved and its slides are rendered.

Either way the post ends up rendered and in the queue (see lifecycle.rendered):

    create(topic, images, notes)  you pick the topic and the pictures (the Crear page)
    create_auto()                 Claude picks a fresh topic, then pictures for it (the create job)

Errors come out as llm.LLMError, render.RenderError or ValueError, with a message in Spanish. If rendering
fails the draft stays saved, so it can be fixed and rendered again from the dashboard.
"""

from __future__ import annotations

from typing import Callable

import photos
import pinterest
import render
import store
import writer

# report(stage, done): `stage` (tema, fotos, texto, slides) starts now; `done`, if given, is what was just
# finished, in the worm's first person ("Elegí el tema «X»").
Report = Callable[..., None]
# How many published topics the worm looks back on so as not to repeat itself.
RECENT_PUBLISHED = 30


def _quiet(stage: str, done: str | None = None) -> None:
    pass


def create(topic: str, images: list[str], notes: str = "", log_message: str | None = None,
           report: Report = _quiet) -> dict:
    """Writes the carousel about `topic` on `images` (in slide order), saves it and renders it.
    Returns the rendered post."""
    config = store.load_config()
    report("texto")
    post = store.new_post(topic, writer.write_deck(topic, config, images, notes))
    if log_message:
        store.update_post(post["id"], log_message=log_message)
    report("slides", f"Escribí los textos de «{topic}»")
    return render.render_post(post["id"])


def recent_topics(posts: list[dict], published: int = RECENT_PUBLISHED) -> list[str]:
    """What not to repeat: every post not published yet (the queue, drafts…) and the last `published` published.
    `posts` newest first, as store.list_posts returns them."""
    waiting = [p["topic"] for p in posts if p["status"] != "publicado"]
    done = [p["topic"] for p in posts if p["status"] == "publicado"][:published]
    return list(dict.fromkeys(waiting + done))


def create_auto(report: Report = _quiet, finder: pinterest.Finder = pinterest.CHROME) -> dict:
    """Claude picks a topic not used lately, then the pictures come for it (photos.photos_for), then the carousel
    is made as in create()."""
    config = store.load_config()
    if not config["photos"]["auto_search"] and not store.list_images():  # checked first: no topic for nothing
        raise ValueError("No hay fotos en la biblioteca: agregá algunas en Imágenes")
    report("tema")
    idea = writer.pick_topic(config, recent_topics(store.list_posts()))
    report("fotos", f"Elegí el tema «{idea['topic']}»")
    pictures = photos.photos_for(idea["topic"], idea["notes"], config, finder)
    report("texto", pictures["said"])
    return create(idea["topic"], pictures["images"], idea["notes"],
                  log_message=f"Creado solo por Claude. Enfoque: {idea['notes']}", report=report)
