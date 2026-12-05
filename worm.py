"""What the worm is doing and what it did: its state (data/gusano.json) and its activity log (data/actividad.jsonl).

The app only reads these; the worm's work (jobs.py, automation.py) writes them.

    set_state(state, stage=, post_id=, detail=)   what it's doing now; rest() when it's done
    log(message, kind=, post_id=)                  something it did, said in first person
    problem(message, needs=) / clear_problem(...)  a blocking problem, kept until the work it blocked works again
    current()                                      the state, with the pending problem if any
    recent(n)                                      the last n log entries, newest first

States: durmiendo (waiting for the next thing to do), creando (with a stage: tema, fotos, texto, slides),
buscando (syncing Pinterest boards), investigando (hunting trends on TikTok, see tendencias.py), diseñando
(redoing a formato with the Marca), publicando, midiendo, pausado, con_problema. A problem doesn't interrupt the work: while the worm is busy the
state says what it does; when it rests with a problem pending, it rests as con_problema.
"""

from __future__ import annotations

import json
from pathlib import Path

import store

STATE = store.DATA / "gusano.json"
ACTIVITY = store.DATA / "actividad.jsonl"
STATES = ("durmiendo", "creando", "buscando", "investigando", "diseñando", "publicando", "midiendo", "pausado", "con_problema")
STAGES = ("tema", "fotos", "texto", "slides")
# The log is trimmed to its last KEEP_ENTRIES when it grows past MAX_BYTES.
MAX_BYTES = 256 * 1024
KEEP_ENTRIES = 1000

# What a problem needs to be fixed: "claude" (the CLI and its usage) or "chrome" (Chrome, Claude in Chrome and
# the TikTok session; driving Chrome uses Claude too). Work that went well clears the problems it would have hit.
NEEDS = ("claude", "chrome")
CLEARED_BY = {"claude": {"claude"}, "chrome": {"claude", "chrome"}}


# ---------- state ----------

def _load() -> dict:
    try:
        saved = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        saved = {}
    return {"state": "durmiendo", "stage": None, "post_id": None, "detail": "", "since": None, "problem": None,
            **saved}


def current() -> dict:
    """{"state", "stage", "post_id", "detail", "since", "problem": {"message", "needs", "since"} | None}."""
    return _load()


def set_state(state: str, stage: str | None = None, post_id: str | None = None, detail: str = "") -> dict:
    if state not in STATES or state == "con_problema":
        raise ValueError(f"Estado desconocido: {state}")
    if stage is not None and stage not in STAGES:
        raise ValueError(f"Etapa desconocida: {stage}")
    saved = _load()
    if state == "durmiendo" and saved["problem"]:
        state = "con_problema"
    changed = (saved["state"], saved["stage"], saved["post_id"]) != (state, stage, post_id)
    saved.update(state=state, stage=stage, post_id=post_id, detail=detail,
                 since=store.now() if changed or not saved["since"] else saved["since"])
    store.write_json(STATE, saved)
    return saved


def rest() -> dict:
    """Done working: paused if you paused it, otherwise asleep until the next thing (or con_problema)."""
    return set_state("pausado" if store.load_config()["worm"]["paused"] else "durmiendo")


def problem(message: str, needs: str = "claude") -> None:
    """Records a blocking problem with what to do about it ("Abrí Chrome"). Logged once, not on every retry."""
    if needs not in NEEDS:
        raise ValueError(f"Recurso desconocido: {needs}")
    saved = _load()
    if saved["problem"] and saved["problem"]["message"] == message:
        return
    saved["problem"] = {"message": message, "needs": needs, "since": store.now()}
    if saved["state"] == "durmiendo":
        saved.update(state="con_problema", since=store.now())
    store.write_json(STATE, saved)
    log(message, kind="problema")


def clear_problem(worked: str = "chrome") -> None:
    """Work that uses `worked` went well: the problems it would have hit are gone."""
    saved = _load()
    pending = saved["problem"]
    if not pending or pending["needs"] not in CLEARED_BY[worked]:
        return
    saved["problem"] = None
    if saved["state"] == "con_problema":
        saved.update(state="durmiendo", since=store.now())
    store.write_json(STATE, saved)
    log("Se arregló lo que me frenaba; sigo con lo mío.", kind="arreglado")


def blocking(error: str) -> tuple[str, str] | None:
    """(what to do, what it needs) if `error` is something only you can fix; None if retrying may be enough."""
    text = error.lower()
    if "claude` en el path" in text or "no se encontró el cli" in text:
        return "No encuentro Claude Code: instalalo e iniciá sesión.", "claude"
    if any(k in text for k in ("usage limit", "rate limit", "límite de uso", "limit reached", "hit your limit")):
        return "Llegué al límite de uso de Claude: sigo solo cuando se renueve.", "claude"
    if "captcha" in text:
        return "TikTok o Pinterest me pidió un captcha en Chrome: resolvelo a mano y sigo solo.", "chrome"
    if any(k in text for k in ("inicio de sesión", "iniciar sesión", "iniciá sesión", "log in", "login", "sesión vencida",
                               "sesión cerrada", "no hay sesión")):
        return "Volvé a iniciar sesión en TikTok en Chrome.", "chrome"
    if "chrome" in text and any(k in text for k in ("no conectad", "not connected", "cerrad", "closed", "extensi",
                                                    "no está abierto", "no responde")):
        return "Abrí Chrome (con la extensión Claude in Chrome prendida).", "chrome"
    return None


STAGE_WORDS = {"tema": "pensando el tema", "fotos": "buscando las fotos", "texto": "escribiendo los textos",
               "slides": "armando los slides"}


def sentence(now: dict, next_step: dict | None = None) -> str:
    """What the worm says about itself, in first person: `now` is current(), `next_step` automation.next_step()."""
    state = now["state"]
    if state == "pausado":
        return "Estoy en pausa. Cuando me reanudes, sigo con lo mío."
    if state == "con_problema":
        return f"Tengo un problema: {now['problem']['message']}" if now.get("problem") else "Tengo un problema."
    if state == "creando":
        return f"Estoy armando un post nuevo: {STAGE_WORDS.get(now.get('stage'), 'trabajando')}."
    if state == "investigando":
        doing = f" Ahora: {now['detail']}." if now.get("detail") else ""
        return f"Estoy mirando qué pega en TikTok para aprender un formato nuevo.{doing}"
    if state == "diseñando":
        return "Estoy rediseñando un formato con tu marca."
    if state == "buscando":
        return "Estoy revisando tus tableros de Pinterest por fotos nuevas."
    if state == "publicando":
        return "Estoy publicando en TikTok."
    if state == "midiendo":
        return "Estoy leyendo cómo les va a tus publicaciones."
    if next_step:
        at = next_step["at"][11:16]
        if next_step.get("topic"):
            return f"Estoy durmiendo. A las {at} publico «{next_step['topic']}»."
        return f"Estoy durmiendo. A las {at} me toca publicar, pero no tengo videos listos: voy a armar uno."
    return "Estoy durmiendo. No tengo horarios para publicar."


# ---------- activity log ----------

def log(message: str, kind: str = "info", post_id: str | None = None) -> dict:
    entry = {"at": store.now(), "kind": kind, "message": message, "post_id": post_id}
    ACTIVITY.parent.mkdir(parents=True, exist_ok=True)
    with ACTIVITY.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    if ACTIVITY.stat().st_size > MAX_BYTES:
        _trim(ACTIVITY)
    return entry


def _trim(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()[-KEEP_ENTRIES:]
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)


def recent(n: int = 50) -> list[dict]:
    """The last `n` entries, newest first."""
    if not ACTIVITY.exists():
        return []
    entries = []
    for line in reversed(ACTIVITY.read_text(encoding="utf-8").splitlines()):
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
        if len(entries) == n:
            break
    return entries
