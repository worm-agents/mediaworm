"""The life of a post (Publicación): borrador → listo → publicando → publicado, or back to the queue / error.

Every status change goes through a named transition here, so the rules live in one place: which states a
transition may start from, when a failed publish is retried, and what is reset when a post goes back to the
queue. store.py only keeps the raw JSON; nothing else sets `status`, `failed_attempts` or `last_error`.
The views (queue, publishing…) take a list of posts from store.list_posts().
"""

from __future__ import annotations

import store

# Post statuses, in the order a post goes through them, with their label in the dashboard.
STATUSES = {
    "borrador": "Borrador",
    "listo": "Listo para publicar",
    "publicando": "Publicando…",
    "publicado": "Publicado",
    "error": "Error al publicar",
}
# A post that fails this many times in a row stops being retried and is left as «Error al publicar».
MAX_PUBLISH_ATTEMPTS = 3

_UNCHANGED = object()


class TransitionError(ValueError):
    """The post can't make that move from the state it is in."""


def label(post: dict) -> str:
    return STATUSES.get(post["status"], post["status"])


# ---------- views over a list of posts ----------

def queue(posts: list[dict]) -> list[dict]:
    """Ready posts, oldest first: the order they go out."""
    return sorted([p for p in posts if p["status"] == "listo" and p.get("slides")], key=lambda p: p["created"])


def publishing(posts: list[dict]) -> list[dict]:
    return [p for p in posts if p["status"] == "publicando"]


def published_posts(posts: list[dict]) -> list[dict]:
    return [p for p in posts if p["status"] == "publicado"]


def to_review(posts: list[dict]) -> list[dict]:
    """Posts that need a look: stuck publishing, given up on, or never rendered."""
    return [p for p in posts if p["status"] in ("publicando", "error", "borrador")]


def failed_recently(posts: list[dict]) -> list[dict]:
    """Posts whose last publish failed: still retried (listo) or given up on (error)."""
    return [p for p in posts if p["status"] in ("listo", "error") and p.get("last_error")]


# ---------- transitions ----------

def _load(post_id: str, allowed: tuple[str, ...], action: str) -> dict:
    post = store.load_post(post_id)
    if post is None:
        raise ValueError(f"No existe la publicación {post_id}")
    if post["status"] not in allowed:
        raise TransitionError(f"No se puede {action} «{post['topic']}»: está {label(post).lower()}")
    return post


def _back_to_queue() -> dict:
    """What a post forgets when it goes back to the queue by hand: it starts a fresh run of attempts."""
    return {"status": "listo", "failed_attempts": 0, "last_error": None}


# A publish run that failed or was cut may have pressed Publicar first. This flag survives going back to the
# queue, and makes the next publish check TikTok Studio for the post before uploading it again.
MAY_BE_ON_TIKTOK = "may_be_on_tiktok"


def rendered(post_id: str, slides: list[str], video: str | None, warnings: list[str]) -> dict:
    """The slides (and video) are made. A draft, or a post that had given up, goes into the queue; a post
    already publishing or published keeps its state."""
    post = _load(post_id, tuple(STATUSES), "renderizar")
    changes = {"slides": slides, "video": video, "render_warnings": warnings}
    if post["status"] in ("borrador", "error"):
        changes |= _back_to_queue()
    return store.update_post(post_id, **changes,
                             log_message=f"Renderizado: {len(slides)} slides" + (" y video" if video else ""))


def start_publishing(post_id: str, sound=_UNCHANGED, reason: str = "Claude in Chrome empezó a publicar") -> dict:
    """The post is being published now. `sound` is the TikTok sound chosen for it ({"name", "artist"} or None
    for no sound); left out, the one already chosen stays."""
    _load(post_id, ("borrador", "listo", "error", "publicando"), "publicar")
    changes = {"status": "publicando"}
    if sound is not _UNCHANGED:
        changes |= {"sound": sound["name"] if sound else None, "sound_artist": sound.get("artist") if sound else None}
    return store.update_post(post_id, **changes, log_message=reason)


def published(post_id: str, url: str | None, message: str) -> dict:
    """TikTok confirmed it. Accepted from any state: it is on TikTok whatever the dashboard thought."""
    _load(post_id, tuple(STATUSES), "marcar como publicada")
    return store.update_post(post_id, status="publicado", published_at=store.now(), tiktok_url=url or None,
                             last_error=None, failed_attempts=0, **{MAY_BE_ON_TIKTOK: False}, log_message=f"Publicado. {message}")


def publish_failed(post_id: str, message: str) -> dict:
    """A failed publish goes back to the queue (the next try first checks it isn't already on TikTok, because
    of MAY_BE_ON_TIKTOK) until it has failed MAX_PUBLISH_ATTEMPTS times; then it's left as an error to look at."""
    post = _load(post_id, ("borrador", "listo", "publicando", "error"), "marcar como fallida")
    attempts = int(post.get("failed_attempts") or 0) + 1
    if attempts >= MAX_PUBLISH_ATTEMPTS:
        return store.update_post(post_id, status="error", failed_attempts=attempts, last_error=message,
                                 **{MAY_BE_ON_TIKTOK: True}, log_message=f"{message} (intento {attempts}: no se reintenta más)")
    return store.update_post(post_id, status="listo", failed_attempts=attempts, last_error=message,
                             **{MAY_BE_ON_TIKTOK: True}, log_message=f"{message} (intento {attempts}: vuelve a la cola)")


def requeue(post_id: str, reason: str = "Vuelta a la cola a mano") -> dict:
    """Back to the queue by hand, with a fresh count of attempts. A published post, or one being published,
    can't go back (mark the stuck one as an error first)."""
    _load(post_id, ("borrador", "listo", "error"), "volver a la cola")
    return store.update_post(post_id, **_back_to_queue(), log_message=reason)


def mark_error(post_id: str, reason: str) -> dict:
    """Out of the queue: a run that was cut halfway, or a post that can't be published as it is."""
    post = _load(post_id, ("borrador", "listo", "publicando", "error"), "marcar como error")
    cut = {MAY_BE_ON_TIKTOK: True} if post["status"] == "publicando" else {}
    return store.update_post(post_id, status="error", **cut, log_message=reason)


def start_rehearsal(post_id: str) -> dict:
    """A rehearsal does everything but press Publicar; it doesn't change the status."""
    return store.update_post(post_id, rehearsing=True, log_message="Ensayo en TikTok (sin publicar)")


def end_rehearsal(post_id: str, message: str) -> dict:
    return store.update_post(post_id, rehearsing=False, log_message=message)
