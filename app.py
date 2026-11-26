"""MediaWorm dashboard: make photo carousels from Pinterest pictures and publish them to TikTok."""

from __future__ import annotations

import importlib
import os
import threading
from datetime import datetime, time
from pathlib import Path

import pandas as pd
import streamlit as st

import automation
import create
import deck as deck_mod
import jobs
import lifecycle
import llm
import pinterest
import publisher
import render
import settings
import store
import tiktok
import worm
import writer

# Streamlit re-runs this file but caches imported modules for the whole process; reload the ones edited on
# disk. The file date is kept on the module itself (not per browser session), and a module without one is
# reloaded once, since it may have been imported before this check existed.
for _module in (deck_mod, settings, store, lifecycle, llm, tiktok, pinterest, render, writer, worm, create, publisher,
                jobs, automation):
    _mtime = Path(_module.__file__).stat().st_mtime
    if getattr(_module, "_mw_mtime", None) != _mtime:
        importlib.reload(_module)
        _module._mw_mtime = _mtime

ASSETS = Path(__file__).parent / "assets"
st.set_page_config(page_title="MediaWorm", page_icon=str(ASSETS / "mediaworm.png"), layout="wide")
st.markdown("""
<style>
  .block-container { max-width: 1180px; padding-top: 3.2rem; }
  [data-testid="stImage"] img { aspect-ratio: 9 / 16; object-fit: cover; border-radius: 8px; }
  [data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; }
  .mw-head { display: flex; align-items: center; gap: .8rem; margin-bottom: .2rem; }
  .mw-head h1 { margin: 0; padding: 0; font-size: 1.9rem; }
  .mw-muted { color: #9b9ba3; font-size: .92rem; }
  .mw-pill { display: inline-block; padding: .1rem .6rem; border-radius: 999px; font-size: .8rem;
             border: 1px solid #3a3a40; color: #c9c9cf; }
  .mw-pill.publicado { border-color: #e8738a; color: #f6b3c0; }
  .mw-pill.error { border-color: #ff6b5a; color: #ff9d90; }
</style>
""", unsafe_allow_html=True)

config = store.load_config()


def header(title: str, subtitle: str = "") -> None:
    icon = (ASSETS / "mediaworm.svg").read_text(encoding="utf-8").replace("<svg ", "<svg width='44' height='44' ", 1)
    left, right = st.columns([6, 1], vertical_alignment="center")
    left.markdown(f"<div class='mw-head'>{icon}<h1>{title}</h1></div>", unsafe_allow_html=True)
    with right.popover("Apagar", icon=":material/power_settings_new:", width="stretch"):
        st.markdown("Cierra el tablero. Lo que se esté publicando y la automatización siguen corriendo aparte.")
        if st.button("Apagar MediaWorm", type="primary", width="stretch"):
            shutdown()
    if subtitle:
        st.markdown(f"<p class='mw-muted'>{subtitle}</p>", unsafe_allow_html=True)


def shutdown() -> None:
    """Stops the dashboard process (and with it launcher.pyw). Publishing runs in its own process, so it isn't cut."""
    st.success("MediaWorm se apagó. Podés cerrar esta pestaña; para volver a abrirlo, usá el acceso directo.")
    threading.Timer(1.0, lambda: os._exit(0)).start()
    st.stop()


def fmt(n) -> str:
    return f"{int(n or 0):,}".replace(",", ".")


def when(iso: str | None) -> str:
    return (iso or "")[:16].replace("T", " ")


def short_date(text: str) -> str:
    """'2026-11-18 10:42' (or ISO) → '18/11 10:42'; the day alone when there's no time."""
    text = (text or "").replace("T", " ")
    day = f"{text[8:10]}/{text[5:7]}" if len(text) >= 10 else text
    return f"{day} {text[11:16]}" if len(text) >= 16 else day


def slot_text(slot: datetime) -> str:
    return f"{automation.DAYS[slot.weekday()]} {slot:%d/%m %H:%M}"


def image_names() -> list[str]:
    return [p.name for p in store.list_images()]


def sound_label(sound: dict | None) -> str:
    if not sound:
        return "sin sonido"
    return f"{sound['name']} — {sound['artist']}" if sound.get("artist") else sound["name"]


def slides_strip(post: dict, limit: int = 6) -> None:
    paths = [store.ROOT / rel for rel in (post.get("slides") or [])[:limit]]
    paths = [p for p in paths if p.exists()]
    if not paths:
        st.caption("Sin slides renderizados.")
        return
    cols = st.columns(limit)
    for i, path in enumerate(paths):
        cols[i].image(str(path), width="stretch")


# ---------------------------------------------------------------- Resumen

@st.dialog("Subir video", width="large")
def upload_dialog() -> None:
    posts = store.list_posts()
    ready = lifecycle.queue(posts)
    if not ready:
        st.info("No hay videos listos para subir. Creá uno en **Crear**.")
        return
    by_id = {p["id"]: p for p in ready}
    post_id = st.selectbox("Video", list(by_id), format_func=lambda i: f"{by_id[i]['created'][:10]} · {by_id[i]['topic']}")
    post = by_id[post_id]
    slides_strip(post)
    st.code(deck_mod.caption_text(post["deck"]), language=None)

    sound = None
    if config["music"]["mode"] == "mp3":
        st.caption(f"Se sube como video con el MP3 «{config['music']['mp3']}».")
    else:
        options = settings.active_sounds(config)
        if options:
            suggested = automation.next_sound(config, posts)
            names = [s["name"] for s in options]
            sound = st.selectbox("Sonido", options, index=names.index(suggested["name"]), format_func=sound_label,
                                 help="Viene elegido el que toca según la rotación de Publicaciones.")
        else:
            st.warning("No hay sonidos cargados: se sube sin sonido. Agregalos en **Publicaciones**.")
    visibility = "para todos" if config["publishing"]["visibility"] == "everyone" else "solo para vos"
    st.caption(f"Se publica en @{config['account'].get('tiktok_handle') or '¿?'}, {visibility}. Dejá Chrome abierto.")
    busy = jobs.running("publish")
    if busy:
        st.info("Ya se está publicando otro video en tu Chrome: esperá a que termine.", icon="⏳")
    if st.button("Publicar en TikTok", type="primary", width="stretch", disabled=busy):
        lifecycle.start_publishing(post_id, sound=sound, reason="Publicación pedida desde el resumen")
        jobs.start("publish", post_id)
        st.session_state["flash"] = f"Claude in Chrome está publicando «{post['topic']}»."
        st.rerun()


@st.fragment(run_every=4)
def create_status() -> None:
    """Shown while a video is being created; refreshes itself and reloads the page when it's done."""
    st.session_state["watching_create"] = True
    job = jobs.status("create")
    if job["state"] == "running":
        total = int(job.get("total") or 1)
        if total > 1:
            done = int(job.get("done") or 0) + int(job.get("failed") or 0)
            st.info(f"Claude está creando videos ({done} de {total} listos): elige tema y fotos, escribe y arma "
                    "los slides…", icon="⏳")
            st.progress(done / total)
        else:
            st.info("Claude está creando un video: elige tema y fotos, escribe y arma los slides…", icon="⏳")
    else:
        st.rerun(scope="app")


def page_summary() -> None:
    header("MediaWorm", "Carruseles de fotos con texto y música, publicados en TikTok con Claude in Chrome.")
    if flash := st.session_state.pop("flash", None):
        st.toast(flash)

    problems = []
    if not llm.claude_path():
        problems.append("No encuentro el CLI `claude`. Instalá [Claude Code](https://claude.com/claude-code) e iniciá sesión.")
    if not config["account"].get("tiktok_handle"):
        problems.append("Completá tu cuenta de TikTok en **Configuración**.")
    for problem in problems:
        st.warning(problem, icon="⚠️")

    jobs.release_stuck_publishing()
    posts = store.list_posts()
    ready = lifecycle.queue(posts)
    published = lifecycle.published_posts(posts)
    snapshot = store.latest_metrics_snapshot()
    rows = (snapshot or {}).get("posts") or []
    # The account's posts as of the last read, plus what MediaWorm published since.
    newer = [p for p in published if snapshot and (p.get("published_at") or "") > snapshot["at"]]
    total_published = len(rows) + len(newer) if snapshot else len(published)
    views = sum(r.get("views", 0) for r in rows)
    likes = sum(r.get("likes", 0) for r in rows)
    comments = sum(r.get("comments", 0) for r in rows)
    engagement = (likes + comments) / views * 100 if views else 0
    today = datetime.now().date().isoformat()
    published_today = sum(1 for p in published if (p.get("published_at") or "")[:10] == today)

    cols = st.columns(7)
    cols[0].metric("Publicadas", fmt(total_published))
    cols[1].metric("Publicadas hoy", fmt(published_today), help="Videos que MediaWorm publicó hoy.")
    cols[2].metric("Listas para subir", fmt(len(ready)))
    cols[3].metric("Vistas", fmt(views) if rows else "–")
    cols[4].metric("Vistas por post", fmt(views / len(rows)) if rows else "–")
    cols[5].metric("Me gusta", fmt(likes) if rows else "–")
    cols[6].metric("Interacción", f"{engagement:.1f} %" if views else "–",
                   help="(me gusta + comentarios) / vistas. TikTok Studio no muestra los compartidos en la lista.")

    job = jobs.status("metrics")
    running = job["state"] == "running"
    b1, b2, b3 = st.columns(3)
    if b1.button("Subir video", type="primary", width="stretch", icon=":material/upload:", disabled=not ready):
        upload_dialog()
    created = jobs.status("create")
    creating = created["state"] == "running"
    with b2:
        how_many_col, create_col = st.columns([1, 2], vertical_alignment="bottom")
        how_many = how_many_col.number_input("Cantidad", min_value=1, max_value=10, value=1, step=1,
                                             label_visibility="collapsed", disabled=creating,
                                             help="Cuántos videos crear de una.")
        label = "Crear video" if how_many == 1 else f"Crear {how_many} videos"
        if create_col.button(label, width="stretch", icon=":material/add_photo_alternate:", disabled=creating,
                             help="Claude elige temas nuevos y las fotos, escribe los textos y arma los slides. "
                                  "Los videos quedan en la cola. Tarda uno o dos minutos por video."):
            jobs.start("create", str(int(how_many)))
            st.rerun()
    if b3.button("Actualizar métricas", disabled=running, width="stretch", icon=":material/refresh:",
                 help="Claude abre TikTok Studio en tu Chrome y lee los números. Tarda uno o dos minutos."):
        jobs.start("metrics")
        st.toast("Leyendo métricas en TikTok Studio…")
        st.rerun()

    if running:
        st.info("Leyendo métricas en TikTok Studio… Recargá en un rato.", icon="⏳")
    elif job["state"] == "error":
        st.error(f"La última lectura de métricas falló: {job.get('message', '')}")
    elif snapshot:
        st.caption(f"Métricas de toda la cuenta ({len(rows)} publicaciones) según TikTok Studio, leídas el {when(snapshot['at'])}.")
    else:
        st.caption("Todavía no se leyeron las métricas: tocá **Actualizar métricas**.")
    if creating:
        create_status()
    elif created["state"] == "error":
        st.error(f"No se pudo crear el video: {created.get('message', '')}")
    elif created["state"] == "done" and st.session_state.pop("watching_create", False):
        topics = created.get("topics") or [created["topic"]]
        if len(topics) == 1:
            st.success(f"Listo: «{topics[0]}» quedó en la cola.", icon="✅")
        else:
            st.success(f"Listos {len(topics)} videos en la cola: " + ", ".join(f"«{t}»" for t in topics), icon="✅")
        if created.get("message"):
            st.warning(f"Algunos no se pudieron crear: {created['message']}")
    publishing = lifecycle.publishing(posts)
    for post in publishing:
        st.info(f"Publicando «{post['topic']}» en tu Chrome… Recargá para ver el resultado.", icon="⏳")
    for post in lifecycle.failed_recently(posts):
        retry = ("Vuelve a intentarse sola (antes revisa que no esté ya publicado)." if post["status"] == "listo"
                 else "Ya no se reintenta: revisalo y subilo a mano.")
        st.warning(f"No se pudo publicar «{post['topic']}» ({post.get('failed_attempts', 1)} "
                   f"{'intento' if post.get('failed_attempts', 1) == 1 else 'intentos'}): {post['last_error']} {retry}",
                   icon="⚠️")

    if rows:
        st.subheader("Vistas por publicación")
        frame = pd.DataFrame([{
            "Publicación": f"{short_date(r.get('date', ''))} · {r.get('description', '')[:26]}",
            "Vistas": r.get("views", 0),
        } for r in sorted(rows, key=lambda r: r.get("date", ""))])
        st.bar_chart(frame, x="Publicación", y="Vistas", color="#e8738a", height=280, sort=False)

    st.subheader("Videos de MediaWorm")
    if not posts:
        st.markdown("<p class='mw-muted'>Todavía no hay videos. Tocá <b>Crear video</b>.</p>", unsafe_allow_html=True)
        return
    table = pd.DataFrame([{
        "Tema": p["topic"],
        "Estado": lifecycle.label(p),
        "Fecha": when(p.get("published_at") or p["created"]),
        "Sonido": p.get("sound"),
        "Vistas": (p.get("metrics") or {}).get("views"),
        "Me gusta": (p.get("metrics") or {}).get("likes"),
        "Comentarios": (p.get("metrics") or {}).get("comments"),
        "Link": p.get("tiktok_url"),
    } for p in posts])
    for column in ("Vistas", "Me gusta", "Comentarios"):
        table[column] = pd.to_numeric(table[column]).astype("Int64")
    st.dataframe(table, hide_index=True, width="stretch",
                 column_config={"Link": st.column_config.LinkColumn(display_text="Abrir")})


# ---------------------------------------------------------------- Crear

def page_create() -> None:
    header("Crear video", "Elegí un tema y las fotos: Claude escribe los textos, MediaWorm arma los slides y queda en la cola.")
    names = image_names()
    if not names:
        st.info("Primero agregá imágenes en **Imágenes** (links de Pinterest o archivos).")
        return
    topic = st.text_input("Tema", placeholder="Ej.: lo que aprendí de Séneca sobre el tiempo")
    notes = st.text_area("Indicaciones para este video (opcional)", height=80,
                         placeholder="Ej.: que el gancho sea una pregunta; mencioná un dato histórico")
    st.markdown(f"**Fotos**, en el orden en que van en los slides "
                f"(el carrusel tiene {config['carousel']['slides']} slides; si elegís menos, se repiten).")
    chosen: list[str] = st.session_state.setdefault("chosen_images", [])
    grid = st.columns(6)
    for i, name in enumerate(names):
        with grid[i % 6]:
            st.image(str(store.IMAGES / name), width="stretch")
            order = chosen.index(name) + 1 if name in chosen else None
            if st.button(f"✓ {order}" if order else "Elegir", key=f"pick_{name}", width="stretch",
                         type="primary" if order else "secondary"):
                chosen.remove(name) if name in chosen else chosen.append(name)
                st.rerun()
    st.divider()
    if st.button("Crear con Claude", type="primary", disabled=not (topic and chosen), width="stretch"):
        with st.spinner("Claude está escribiendo y MediaWorm arma los slides…"):
            try:
                post = create.create(topic, chosen, notes)
            except (llm.LLMError, render.RenderError, ValueError) as exc:
                st.error(str(exc))
                return
        st.session_state["chosen_images"] = []
        st.session_state["created"] = post["id"]
        st.rerun()

    created = store.load_post(st.session_state["created"]) if st.session_state.get("created") else None
    if created:
        st.success(f"«{created['topic']}» quedó listo para subir y entró en la cola.")
        for warning in created.get("render_warnings") or []:
            st.warning(warning)
        slides_strip(created)
        st.code(deck_mod.caption_text(created["deck"]), language=None)


# ---------------------------------------------------------------- Publicaciones (automatización)

def page_posts() -> None:
    header("Publicaciones", "Cuántas se suben por día, a qué hora, con qué sonido y en qué orden.")
    auto = config["worm"]
    music = config["music"]
    posts = store.list_posts()
    state = automation.load_state()
    ready = lifecycle.queue(posts)
    installed = automation.task_installed()

    # --- status
    now = datetime.now()
    slots = automation.upcoming_slots(now, auto, max(1, len(ready)), state["done_slots"]) if auto.get("times") else []
    s1, s2, s3 = st.columns(3)
    s1.metric("Automatización", "Prendida" if not auto["paused"] and installed else "Apagada")
    s2.metric("En la cola", fmt(len(ready)))
    s3.metric("Próxima", slot_text(slots[0]) if slots and not auto["paused"] else "–")
    if not auto["paused"] and not installed:
        st.warning("La automatización está prendida pero falta la tarea de Windows que la corre. Instalala abajo.", icon="⚠️")
    if not auto["paused"] and ready and len(ready) < len(auto.get("times", [])):
        st.info(f"Quedan {len(ready)} videos en la cola: no alcanzan para un día entero. Creá más en **Crear**.")

    # --- schedule
    st.subheader("Horarios")
    enabled = st.toggle("Publicar solo", not auto["paused"],
                        help="Cuando llega cada horario, Claude in Chrome publica el video más viejo de la cola. "
                             "Chrome tiene que estar abierto y la compu prendida.")
    times = list(auto.get("times") or ["19:00"])
    per_day = st.number_input("Publicaciones por día", 1, 8, len(times))
    while len(times) < per_day:
        last = int(times[-1][:2]) if times else 10
        times.append(f"{min(23, last + 3):02d}:00")
    times = times[:per_day]
    cols = st.columns(min(per_day, 4))
    picked = []
    for i, value in enumerate(times):
        chosen = cols[i % len(cols)].time_input(f"Horario {i + 1}", time.fromisoformat(value), step=900, key=f"time_{i}_{per_day}")
        picked.append(chosen.strftime("%H:%M"))
    days = st.multiselect("Días", list(range(7)), auto.get("days", list(range(7))), format_func=automation.DAYS.__getitem__)
    metric_options = {0: "Nunca (solo a mano)", 6: "Cada 6 horas", 12: "Cada 12 horas", 24: "Una vez por día"}
    every = int(auto.get("metrics_every_hours") or 0)
    metrics_every = st.selectbox("Actualizar métricas solo", list(metric_options), format_func=metric_options.get,
                                 index=list(metric_options).index(every) if every in metric_options else 0)
    st.caption(f"Si la compu estaba apagada a la hora, publica igual hasta {int(automation.GRACE.total_seconds() // 3600)} "
               "horas tarde; después saltea ese horario. Publica de a una, del video más viejo al más nuevo.")
    if st.button("Guardar horarios", type="primary"):
        auto.update(paused=not enabled, times=sorted(set(picked)), days=sorted(days), metrics_every_hours=metrics_every)
        store.save_config(config)
        st.toast("Guardado")
        st.rerun()

    with st.container(border=True):
        t1, t2 = st.columns([3, 1])
        t1.markdown("**Tarea de Windows** — "
                    + (f"instalada: el gusano hace una pasada cada {auto['pass_every_minutes']} minutos mientras tu sesión está abierta."
                       if installed else "no instalada. Sin ella no se publica nada solo."))
        if installed:
            if t2.button("Quitar tarea", width="stretch"):
                automation.uninstall_task()
                st.rerun()
        elif t2.button("Instalar tarea", type="primary", width="stretch"):
            try:
                st.toast(automation.install_task())
            except RuntimeError as exc:
                st.error(str(exc))
            st.rerun()

    # --- sounds
    st.subheader("Sonidos")
    st.markdown("<p class='mw-muted'>Sonidos de TikTok que Claude busca por nombre en el editor. "
                "Destildá uno para dejar de usarlo sin borrarlo.</p>", unsafe_allow_html=True)
    if music["mode"] == "mp3":
        st.info("Ahora se sube como video con un MP3 (Configuración → Música): estos sonidos no se usan.")
    current = music["sounds"]
    edited = st.data_editor(
        pd.DataFrame(current, columns=["name", "artist", "active"]).fillna({"artist": "", "active": True}),
        num_rows="dynamic", hide_index=True, width="stretch", key="sounds_editor",
        column_config={
            "name": st.column_config.TextColumn("Sonido", required=True, width="large"),
            "artist": st.column_config.TextColumn("Artista"),
            "active": st.column_config.CheckboxColumn("En uso", default=True),
        })
    rotations = {"order": "En orden: el que hace más tiempo que no se usa",
                 "random": "Al azar (sin repetir el último)",
                 "fixed": "Siempre el primero de la lista"}
    rotation = st.radio("Rotación", list(rotations), format_func=rotations.get,
                        index=list(rotations).index(music["rotation"]))
    if st.button("Guardar sonidos", type="primary"):
        rows = [{"name": str(r["name"]).strip(), "artist": str(r.get("artist") or "").strip(), "active": bool(r.get("active", True))}
                for r in edited.to_dict("records") if str(r.get("name") or "").strip() and str(r.get("name")) != "nan"]
        music.update(sounds=rows, rotation=rotation)
        store.save_config(config)
        st.toast("Sonidos guardados")
        st.rerun()

    # --- queue
    st.subheader("Cola")
    if not ready:
        st.markdown("<p class='mw-muted'>No hay videos listos. Creá uno en <b>Crear</b>.</p>", unsafe_allow_html=True)
    else:
        simulated = list(posts)
        lines = []
        for i, post in enumerate(ready):
            slot = slots[i] if i < len(slots) and not auto["paused"] else None
            sound = automation.next_sound(config, simulated) if music["mode"] != "mp3" else None
            if sound:
                simulated.append({"sound": sound["name"], "published_at": (slot or now).isoformat() + f"#{i}"})
            lines.append({"#": i + 1, "Tema": post["topic"], "Sale": slot_text(slot) if slot else "–",
                          "Sonido": ("al azar" if music["rotation"] == "random" else sound_label(sound))
                          if music["mode"] != "mp3" else "MP3", "Creado": post["created"][:10]})
        st.dataframe(pd.DataFrame(lines), hide_index=True, width="stretch")
        by_id = {p["id"]: p for p in ready}
        q1, q2 = st.columns([3, 1])
        target = q1.selectbox("Sacar de la cola", list(by_id), format_func=lambda i: by_id[i]["topic"],
                              label_visibility="collapsed")
        if q2.button("Eliminar video", width="stretch", help="Lo borra de MediaWorm (no toca TikTok)."):
            store.delete_post(target)
            st.rerun()

    stuck = lifecycle.to_review(posts)
    if stuck:
        st.subheader("Para revisar")
        for post in stuck:
            with st.container(border=True):
                c1, c2 = st.columns([3, 1])
                last = (post.get("log") or [{}])[-1].get("message", "")
                c1.markdown(f"**{post['topic']}** · {lifecycle.label(post)}")
                c1.caption(last[:300])
                if post["status"] == "publicando":
                    if c2.button("Marcar como error", key=f"err_{post['id']}", width="stretch",
                                 help="Si el proceso se cortó y quedó en «Publicando…»"):
                        try:
                            lifecycle.mark_error(post["id"], "Marcado como error a mano")
                        except lifecycle.TransitionError as exc:
                            st.error(str(exc))
                        else:
                            st.rerun()
                elif c2.button("Volver a la cola", key=f"q_{post['id']}", width="stretch",
                               help="Revisá antes en TikTok Studio que no se haya publicado."):
                    try:
                        render.render_post(post["id"])
                        lifecycle.requeue(post["id"], "Vuelta a la cola a mano")
                    except (render.RenderError, lifecycle.TransitionError) as exc:
                        st.error(str(exc))
                    else:
                        st.rerun()

    with st.expander("Actividad de la automatización"):
        st.caption(f"Última revisión: {when(state.get('last_tick')) or 'nunca'}")
        for entry in worm.recent(20):
            st.markdown(f"<span class='mw-muted'>{when(entry['at'])}</span> — {entry['message']}", unsafe_allow_html=True)


# ---------------------------------------------------------------- Imágenes

def page_images() -> None:
    header("Imágenes", "Tu biblioteca de fotos. Quedan en data/imagenes y nunca se suben al repo.")
    left, right = st.columns(2)
    with left:
        with st.form("pins", clear_on_submit=True):
            links = st.text_area("Links de Pinterest, uno por línea", height=110,
                                 placeholder="https://pinterest.com/pin/…\nhttps://pin.it/…")
            if st.form_submit_button("Guardar desde Pinterest", type="primary") and links.strip():
                for link in [line.strip() for line in links.splitlines() if line.strip()]:
                    try:
                        saved = pinterest.save_from_url(link)
                        st.success(f"Guardada: {saved.name}")
                    except (pinterest.PinterestError, ValueError) as exc:
                        st.error(f"{link}: {exc}")
    with right:
        with st.form("upload", clear_on_submit=True):
            files = st.file_uploader("O subí archivos (JPG, PNG o WEBP)", accept_multiple_files=True,
                                     type=["jpg", "jpeg", "png", "webp"])
            if st.form_submit_button("Subir") and files:
                for file in files:
                    store.add_file(store.IMAGES, file.name, file.getvalue(), store.IMAGE_EXTENSIONS)
                st.success(f"{len(files)} imágenes agregadas")
    st.markdown("<p class='mw-muted'>Elegí fotos de al menos 1080 px de ancho, verticales si podés, "
                "y con espacio libre donde va el texto.</p>", unsafe_allow_html=True)
    images = store.list_images()
    st.subheader(f"Biblioteca ({len(images)})")
    grid = st.columns(6)
    for i, path in enumerate(images):
        with grid[i % 6]:
            st.image(str(path), width="stretch")
            if st.button("Borrar", key=f"del_{path.name}", width="stretch"):
                store.delete_file(store.IMAGES, path.name)
                st.rerun()


# ---------------------------------------------------------------- Configuración

def page_settings() -> None:
    header("Configuración")
    account, carousel, music, pub, models = (config[k] for k in ("account", "carousel", "music", "publishing", "models"))
    with st.form("settings"):
        st.subheader("Cuenta")
        c1, c2 = st.columns(2)
        account["tiktok_handle"] = c1.text_input("Usuario de TikTok", account["tiktok_handle"], placeholder="@tucuenta",
                                                 help="Claude comprueba que sea la cuenta abierta en Chrome antes de publicar.")
        account["language"] = c2.selectbox("Idioma de los textos", ["es", "en"], index=["es", "en"].index(account["language"]),
                                           format_func={"es": "Español", "en": "Inglés"}.get)
        account["niche"] = st.text_input("Nicho", account["niche"], placeholder="Ej.: estoicismo y disciplina para estudiantes")
        account["tone"] = st.text_area("Tono", account["tone"], height=70)
        account["instructions"] = st.text_area("Instrucciones para Claude", account["instructions"], height=90,
                                               placeholder="Ej.: nunca prometas resultados; citá la fuente si mencionás un dato")

        st.subheader("Carrusel")
        c1, c2 = st.columns(2)
        carousel["slides"] = c1.slider("Slides por carrusel", 3, deck_mod.LIMITS["max_slides"], int(carousel["slides"]))
        positions = {"top": "Arriba", "center": "Centro", "bottom": "Abajo"}
        carousel["text_position"] = c2.selectbox("Posición del texto por defecto", list(positions), format_func=positions.get,
                                                 index=list(positions).index(carousel["text_position"]))
        carousel["fixed_hashtags"] = deck_mod.normalize_hashtags(
            st.text_input("Hashtags fijos (van en todas)", " ".join(carousel["fixed_hashtags"])))
        closing = carousel["closing"]
        closing["enabled"] = st.checkbox("El último slide promociona algo (tu app, tu marca, tu link)", closing["enabled"])
        c1, c2 = st.columns(2)
        closing["brand"] = c1.text_input("Marca", closing["brand"], placeholder="Ej.: LifePrime")
        closing["link"] = c2.text_input("Link que se muestra", closing["link"], placeholder="Ej.: lifeprime.app")

        st.subheader("Música")
        modes = {"tiktok": "Sonido de TikTok (carrusel de fotos)", "mp3": "MP3 propio (se sube como video)"}
        music["mode"] = st.radio("Cómo se agrega", list(modes), format_func=modes.get, index=list(modes).index(music["mode"]),
                                 help="Con el sonido de TikTok, Claude lo busca por nombre en el editor. Con un MP3, "
                                      "MediaWorm arma un video con los slides y la canción.")
        st.caption("Los sonidos de TikTok y su rotación se eligen en **Publicaciones**.")
        songs = [p.name for p in store.list_music()]
        c1, c2 = st.columns(2)
        music["mp3"] = c1.selectbox("MP3", [""] + songs, index=([""] + songs).index(music["mp3"]) if music["mp3"] in songs else 0,
                                    format_func=lambda s: s or "—")
        music["seconds_per_slide"] = c2.number_input("Segundos por slide (video)", 1.0, 10.0,
                                                     float(music["seconds_per_slide"]), 0.5)

        st.subheader("Publicación")
        c1, c2 = st.columns(2)
        pub["visibility"] = c1.selectbox("Quién la puede ver", ["everyone", "self"],
                                         index=["everyone", "self"].index(pub["visibility"]),
                                         format_func={"everyone": "Todos", "self": "Solo yo (para probar)"}.get)
        pub["allow_comments"] = c2.checkbox("Permitir comentarios", pub["allow_comments"])
        c1, c2 = st.columns(2)
        options = ["haiku", "sonnet", "opus"]
        models["writer"] = c1.selectbox("Modelo para escribir", options, index=options.index(models["writer"]))
        models["browser"] = c2.selectbox("Modelo para Chrome", options, index=options.index(models["browser"]))

        if st.form_submit_button("Guardar configuración", type="primary"):
            store.save_config(config)
            st.success("Guardado")

    with st.form("music_upload", clear_on_submit=True):
        song = st.file_uploader("Agregar un MP3", type=["mp3", "m4a", "wav", "aac"])
        if st.form_submit_button("Subir canción") and song:
            store.add_file(store.MUSIC, song.name, song.getvalue(), store.MUSIC_EXTENSIONS)
            st.rerun()


PAGES = {
    "summary": st.Page(page_summary, title="Resumen", icon=":material/insights:", default=True),
    "posts": st.Page(page_posts, title="Publicaciones", icon=":material/schedule:", url_path="publicaciones"),
    "images": st.Page(page_images, title="Imágenes", icon=":material/photo_library:", url_path="imagenes"),
    "create": st.Page(page_create, title="Crear", icon=":material/add_photo_alternate:", url_path="crear"),
    "settings": st.Page(page_settings, title="Configuración", icon=":material/settings:", url_path="configuracion"),
}
st.navigation(list(PAGES.values()), position="top").run()
