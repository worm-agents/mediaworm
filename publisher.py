"""Publishes posts and reads their metrics on TikTok, through a TikTok Studio adapter (tiktok.py).

It runs as a background job (jobs.py) so the dashboard stays responsive (a post takes a few minutes).
Nothing is published unless you press Publicar in the dashboard or turn the automation on.
"""

from __future__ import annotations

import re
import sys
import unicodedata

import lifecycle
import store
import tiktok


def rehearse(post_id: str, studio: tiktok.Studio = tiktok.CHROME) -> dict:
    """Does everything except pressing Publicar, then discards the draft. Logs what worked."""
    config = store.load_config()
    post = store.load_post(post_id)
    if post is None or not post.get("slides"):
        raise SystemExit("La publicación no existe o no está renderizada")
    lifecycle.start_rehearsal(post_id)
    try:
        result = studio.upload(post, config, rehearsal=True)
        message = f"Ensayo terminado ({'con' if result['sound_added'] else 'sin'} sonido). {result['message']}"
    except Exception as exc:  # noqa: BLE001
        result, message = {}, f"El ensayo falló: {exc}"
    lifecycle.end_rehearsal(post_id, message)
    return result


def publish(post_id: str, studio: tiktok.Studio = tiktok.CHROME) -> dict:
    config = store.load_config()
    post = store.load_post(post_id)
    if post is None:
        raise SystemExit(f"No existe {post_id}")
    if not post.get("slides"):
        return lifecycle.mark_error(post_id, "Falta renderizar los slides antes de publicar")
    post = lifecycle.start_publishing(post_id)
    try:
        result = studio.upload(post, config)
    except Exception as exc:  # noqa: BLE001 - any failure must leave the post out of «Publicando…»
        return lifecycle.publish_failed(post_id, str(exc))
    if result["published"]:
        return lifecycle.published(post_id, result["url"], result["message"])
    return lifecycle.publish_failed(post_id, f"No se publicó. {result['message']}")


def _key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", text)[:40]


def match_metrics(posts: list[dict], rows: list[dict]) -> dict[str, dict]:
    """Pairs TikTok rows with our posts: by link first, then by the start of the caption."""
    by_url = {r["url"].split("?")[0]: r for r in rows if r.get("url")}
    by_caption = {_key(r["description"]): r for r in rows if _key(r.get("description", ""))}
    matched = {}
    for post in posts:
        if post.get("status") != "publicado":
            continue
        row = by_url.get((post.get("tiktok_url") or "").split("?")[0])
        if row is None:
            key = _key(post["deck"].get("caption", ""))
            row = next((r for k, r in by_caption.items() if key and (k.startswith(key[:25]) or key.startswith(k[:25]))), None)
        if row:
            matched[post["id"]] = row
    return matched


def refresh_metrics(studio: tiktok.Studio = tiktok.CHROME) -> dict:
    """Reads the account's posts in TikTok Studio, keeps the read and updates the metrics of our posts.
    Raises tiktok.TikTokError if nothing could be read; the last good read stays."""
    config = store.load_config()
    result = studio.read_metrics(config)
    rows = result["rows"]
    if not rows:
        # Claude couldn't read anything (Chrome extension off, logged out…): keep the last good read.
        raise tiktok.TikTokError(result.get("message") or "No se leyó ninguna publicación.")
    store.record_metrics_snapshot(rows)
    matched = match_metrics(store.list_posts(), rows)
    for post_id, row in matched.items():
        changes = {"metrics": {k: row.get(k, 0) for k in ("views", "likes", "comments", "shares")} | {"updated": store.now()}}
        post = store.load_post(post_id)
        if post and not post.get("tiktok_url") and row.get("url"):
            changes["tiktok_url"] = row["url"]
        store.update_post(post_id, **changes)
    return {"read": len(rows), "matched": len(matched), "message": result.get("message", "")}


if __name__ == "__main__":
    # Kept for older launchers: the background jobs now live in jobs.py.
    import jobs
    jobs.main(sys.argv[1:])