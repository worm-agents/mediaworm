"""Creating a post in one step: Claude writes the text, the post is saved and rendered. A post is made with a
formato (formatos.py): the classic carousel, the phrases video, or one learned from a viral video. The worm takes
turns among the formatos in rotation (formatos.next_formato).

Either way the post ends up rendered and in the queue (see lifecycle.rendered):

    create(topic, images, notes, formato=…)  you pick the topic, the formato and the pictures («Meter uno mío»)
    create_auto()                            the worm picks the formato, a fresh topic, then pictures for it

and an existing post can be written again (rewrite) or have its texts edited by hand (edit_texts).

Errors come out as llm.LLMError, render.RenderError or ValueError, with a message in Spanish. If rendering
fails the draft stays saved, so it can be fixed and rendered again from the app.
"""

from __future__ import annotations

from typing import Callable

from deck import normalize_hashtags, validate_deck
import formatos
import photos
import pinterest
import render
import store
import video
import writer

# report(stage, done): `stage` (tema, fotos, texto, slides) starts now; `done`, if given, is what was just
# finished, in the worm's first person ("Elegí el tema «X»").
Report = Callable[..., None]
# How many published topics the worm looks back on so as not to repeat itself.
RECENT_PUBLISHED = 30
# What a video asks of its pictures, on top of the topic.
VIDEO_PHOTOS = ("Para un video en blanco y negro: fotos dramáticas y de alto contraste que se vean bien sin color "
                "(estatuas, guerreros, ilustraciones tipo manga o grabado, siluetas, retratos con sombra).")


def _quiet(stage: str, done: str | None = None) -> None:
    pass


def _formato(formato_id: str) -> dict:
    formato = formatos.get(formato_id)
    if formato is None:
        raise ValueError(f"No existe el formato {formato_id}")
    return formato


def _write(formato: dict, topic: str, config: dict, images: list[str], notes: str) -> dict:
    if formato["id"] == "frases":
        return writer.write_video(topic, config, images, notes, photos.descriptions(images))
    if formato["id"] == "carrusel":
        return writer.write_deck(topic, config, images, notes)
    return writer.write_formato(topic, config, formato, images, notes, photos.descriptions(images))


def create(topic: str, images: list[str], notes: str = "", log_message: str | None = None,
           report: Report = _quiet, formato: str = "carrusel") -> dict:
    """Writes the post about `topic` on `images` (in order) with `formato` (its id), saves it and renders it.
    Returns the rendered post."""
    config = store.load_config()
    chosen = _formato(formato)
    report("texto")
    post = store.new_post(topic, _write(chosen, topic, config, images, notes), chosen["kind"])
    # Kept so the post can be written again (rewrite) with the same pictures and angle.
    store.update_post(post["id"], images=list(images), notes=notes, formato=chosen["id"], log_message=log_message)
    report("slides", f"Escribí los textos de «{topic}»")
    return render.render_post(post["id"])


def rewrite(post_id: str) -> dict:
    """Claude writes the post again (same topic, formato, pictures and angle) and it's rendered again, back in the
    queue."""
    post = store.load_post(post_id)
    if post is None:
        raise ValueError(f"No existe la publicación {post_id}")
    deck = post["deck"]
    parts = deck.get("scenes") or deck.get("slides") or []
    images = post.get("images") or deck.get("images") or list(dict.fromkeys(s["image"] for s in parts if s.get("image")))
    new_deck = _write(_formato(formatos.of_post(post)), post["topic"], store.load_config(), images, post.get("notes", ""))
    store.update_post(post_id, deck=new_deck, log_message="Textos escritos de nuevo")
    return render.render_post(post_id)


def edit_texts(post_id: str, slides: list[dict], caption: str, hashtags, content: dict | None = None) -> dict:
    """Your edit of the texts: `slides` gives, by position, the text of each slide (text for the hook, title and
    body for the others), or of each scene of a video (text). A post of a learned formato takes its whole
    `content` instead. Pictures and types stay. Raises ValueError with the problems if it doesn't fit."""
    post = store.load_post(post_id)
    if post is None:
        raise ValueError(f"No existe la publicación {post_id}")
    if formatos.of_post(post) not in formatos.BUILTINS:
        if not isinstance(content, dict):
            raise ValueError("Falta el contenido")
        deck = {**post["deck"], "content": content, "caption": str(caption or "").strip(),
                "hashtags": normalize_hashtags(hashtags)}
        store.update_post(post_id, deck=deck, log_message="Textos editados a mano")
        return render.render_post(post_id)
    if store.post_format(post) == "video":
        return _edit_video(post, slides, caption, hashtags)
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


def _edit_video(post: dict, scenes: list[dict], caption: str, hashtags) -> dict:
    current = post["deck"]["scenes"]
    if len(scenes) != len(current):
        raise ValueError("La cantidad de escenas no coincide")
    new_scenes = [old if old["type"] == "cierre" else {**old, "text": str(edited.get("text") or "").strip()}
                  for old, edited in zip(current, scenes)]
    deck = {**post["deck"], "scenes": new_scenes, "caption": str(caption or "").strip(),
            "hashtags": normalize_hashtags(hashtags)}
    errors = video.validate_video(deck, {p.name for p in store.list_images()})
    if errors:
        raise ValueError(" · ".join(errors))
    store.update_post(post["id"], deck=deck, log_message="Textos editados a mano")
    return render.render_post(post["id"])


def recent_topics(posts: list[dict], published: int = RECENT_PUBLISHED) -> list[str]:
    """What not to repeat: every post not published yet (the queue, drafts…) and the last `published` published.
    `posts` newest first, as store.list_posts returns them."""
    waiting = [p["topic"] for p in posts if p["status"] != "publicado"]
    done = [p["topic"] for p in posts if p["status"] == "publicado"][:published]
    return list(dict.fromkeys(waiting + done))


def create_auto(report: Report = _quiet, finder: pinterest.Finder = pinterest.CHROME) -> dict:
    """The worm's own post: the formato whose turn it is, a topic not used lately (inspired by the original video,
    for a learned formato), then the pictures (photos.photos_for), then the post as in create()."""
    config = store.load_config()
    posts = store.list_posts()
    formato = formatos.next_formato(formatos.load_all(), posts)
    count = _picture_count(formato, config)
    if count and not config["photos"]["auto_search"] and not store.list_images():  # checked first: no topic for nothing
        raise ValueError("No hay fotos en la biblioteca: agregá algunas en Imágenes")
    report("tema")
    idea = writer.pick_topic(config, recent_topics(posts), formato)
    report("fotos", f"Elegí el tema «{idea['topic']}» con el formato «{formato['name']}»")
    if count:
        pictures = photos.photos_for(idea["topic"], f"{idea['notes']} {_picture_hint(formato)}".strip(), config,
                                     finder, count=count)
    else:
        pictures = {"images": [], "said": "Este formato no lleva fotos"}
    report("texto", pictures["said"])
    post = create(idea["topic"], pictures["images"], idea["notes"], formato=formato["id"],
                  log_message=f"Creado solo por Claude con «{formato['name']}». Enfoque: {idea['notes']}", report=report)
    if formatos.retire_if_used_up(formato["id"], store.list_posts(), config["trends"]["max_uses"]):
        import worm
        worm.log(f"Ya usé {config['trends']['max_uses']} veces el formato «{formato['name']}»: lo saco de la rotación",
                 kind="info")
    return post


def _picture_count(formato: dict, config: dict) -> int:
    if formato["id"] == "frases":
        return config["video"]["phrases"]
    if formato["id"] == "carrusel":
        return config["carousel"]["slides"]
    return formato["images"]["count"]


def _picture_hint(formato: dict) -> str:
    if formato["id"] == "frases":
        return VIDEO_PHOTOS
    if formato["id"] == "carrusel":
        return ""
    return f"Fotos: {formato['images']['hint']}" if formato["images"]["hint"] else ""
