"""Creating a carousel in one step: Claude writes the text, the post is saved and its slides are rendered.

Either way the post ends up rendered and in the queue (see lifecycle.rendered):

    create(topic, images, notes)  you pick the topic and the pictures (the Crear page)
    create_auto()                 Claude picks a fresh topic, then pictures for it (the create job)

and an existing post can be written again (rewrite) or have its texts edited by hand (edit_texts).

Errors come out as llm.LLMError, render.RenderError or ValueError, with a message in Spanish. If rendering
fails the draft stays saved, so it can be fixed and rendered again from the dashboard.
"""

from __future__ import annotations

from typing import Callable

from deck import normalize_hashtags, validate_deck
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
    # Kept so the post can be written again (rewrite) with the same pictures and angle.
    store.update_post(post["id"], images=list(images), notes=notes, log_message=log_message)
    report("slides", f"Escribí los textos de «{topic}»")
    return render.render_post(post["id"])


def rewrite(post_id: str) -> dict:
    """Claude writes the post again (same topic, pictures and angle) and it's rendered again, back in the queue."""
    post = store.load_post(post_id)
    if post is None:
        raise ValueError(f"No existe la publicación {post_id}")
    images = post.get("images") or list(dict.fromkeys(s["image"] for s in post["deck"]["slides"]))
    deck = writer.write_deck(post["topic"], store.load_config(), images, post.get("notes", ""))
    store.update_post(post_id, deck=deck, log_message="Textos escritos de nuevo")
    return render.render_post(post_id)


def edit_texts(post_id: str, slides: list[dict], caption: str, hashtags) -> dict:
    """Your edit of the texts: `slides` gives, by position, the text of each slide (text for the hook, title and
    body for the others). Pictures and slide types stay. Raises ValueError with the problems if it doesn't fit."""
    post = store.load_post(post_id)
    if post is None:
        raise ValueError(f"No existe la publicación {post_id}")
    current = post["deck"]["slides"]
    if len(slides) != len(current):
        raise ValueError("La cantidad de slides no coincide")
    new_slides = []
    for old, edited in zip(current, slides):
        fields = ("text",) if old["type"] == "hook" else ("title", "body")
        new_slides.append({**old, **{k: str(edited.get(k) or "").strip() for k in fields}})
    deck = {**post["deck"], "slides": new_slides, "caption": str(caption or "").strip(),
            "hashtags": normalize_hashtags(hashtags)}
    errors = validate_deck(deck, {p.name for p in store.list_images()})
    if errors:
        raise ValueError(" · ".join(errors))
    store.update_post(post_id, deck=deck, log_message="Textos editados a mano")
    return render.render_post(post_id)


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
