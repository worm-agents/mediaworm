"""Creating a carousel in one step: Claude writes the text, the post is saved and its slides are rendered.

Either way the post ends up rendered and in the queue (see lifecycle.rendered):

    create(topic, images, notes)  you pick the topic and the pictures (the Crear page)
    create_auto()                 Claude picks a fresh topic and pictures too (the create job)

Errors come out as llm.LLMError, render.RenderError or ValueError, with a message in Spanish. If rendering
fails the draft stays saved, so it can be fixed and rendered again from the dashboard.
"""

from __future__ import annotations

import render
import store
import writer


def create(topic: str, images: list[str], notes: str = "", log_message: str | None = None) -> dict:
    """Writes the carousel about `topic` on `images` (in slide order), saves it and renders it.
    Returns the rendered post."""
    config = store.load_config()
    post = store.new_post(topic, writer.write_deck(topic, config, images, notes))
    if log_message:
        store.update_post(post["id"], log_message=log_message)
    return render.render_post(post["id"])


def create_auto() -> dict:
    """Claude picks a topic not used before and the pictures for it, then the carousel is made as in create()."""
    config = store.load_config()
    images = [p.name for p in store.list_images()]
    past = [p["topic"] for p in store.list_posts()]
    idea = writer.pick_idea(config, images, past)
    return create(idea["topic"], idea["images"], idea["notes"],
                  log_message=f"Creado solo por Claude. Enfoque: {idea['notes']}")
