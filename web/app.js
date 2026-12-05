// The Gusano screen: polls the API and renders the worm, its knobs, the timeline and the activity log.
"use strict";

const DAYS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
const STAGES = [["tema", "Tema"], ["fotos", "Fotos"], ["texto", "Texto"], ["slides", "Slides"]];
const STATE_LABEL = {
  durmiendo: "Durmiendo", creando: "Creando", buscando: "Buscando fotos", publicando: "Publicando",
  midiendo: "Midiendo", pausado: "En pausa", con_problema: "Con un problema", investigando: "Mirando TikTok", "diseñando": "Rediseñando",
};
const POLL_MS = 4000;

const $ = (id) => document.getElementById(id);
let knobsDirty = false;  // don't overwrite the form while you're editing it
let paused = false;

// ---------- api ----------

async function api(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Error ${res.status}`);
  return data;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) node.setAttribute(k, v === true ? "" : v);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) node.append(child);
  }
  return node;
}

function when(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const today = new Date();
  const time = d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === today.toDateString()) return `hoy ${time}`;
  const tomorrow = new Date(today); tomorrow.setDate(today.getDate() + 1);
  if (d.toDateString() === tomorrow.toDateString()) return `mañana ${time}`;
  return `${DAYS[(d.getDay() + 6) % 7]} ${d.getDate()}/${d.getMonth() + 1} ${time}`;
}

// ---------- the worm ----------

function renderWorm(data) {
  const state = data.state.state;
  $("worm").className = `worm ${state}`;
  $("state-label").textContent = STATE_LABEL[state] || state;
  $("sentence").textContent = data.sentence;
  const problem = data.state.problem;
  $("problem").hidden = !problem || state === "con_problema";
  if (problem) $("problem").textContent = `Pendiente: ${problem.message}`;
  $("task-warning").hidden = data.task_installed;
  paused = data.knobs.paused;
  $("pause").textContent = paused ? "Reanudar" : "Pausar";
  if (!knobsDirty) renderKnobs(data.knobs);
}

function renderKnobs(knobs) {
  const times = $("times");
  times.replaceChildren(...knobs.times.map(timeInput));
  $("per-day").textContent = `(${knobs.times.length} por día)`;
  $("days").replaceChildren(...DAYS.map((name, i) => el("label", {},
    el("input", { type: "checkbox", value: i, checked: knobs.days.includes(i) }), name)));
  $("rumbo").value = knobs.rumbo;
  $("buffer").value = knobs.buffer;
}

function timeInput(value = "12:00") {
  const box = el("span", {},
    el("input", { type: "time", value, step: 900 }),
    el("button", { type: "button", title: "Sacar", onclick: () => { box.remove(); knobsDirty = true; } }, "✕"));
  return box;
}

async function saveKnobs(event) {
  event.preventDefault();
  const body = {
    times: [...$("times").querySelectorAll("input")].map((i) => i.value).filter(Boolean),
    days: [...$("days").querySelectorAll("input:checked")].map((i) => Number(i.value)),
    rumbo: $("rumbo").value,
    buffer: Number($("buffer").value) || 1,
  };
  try {
    const knobs = await api("PUT", "/api/worm/knobs", body);
    knobsDirty = false;
    renderKnobs({ ...knobs });
    $("knobs-saved").hidden = false;
    setTimeout(() => { $("knobs-saved").hidden = true; }, 2000);
    refresh();
  } catch (err) { alert(err.message); }
}

async function togglePause() {
  $("pause").disabled = true;
  try { await api("POST", "/api/worm/pause", { paused: !paused }); await refresh(); }
  catch (err) { alert(err.message); }
  finally { $("pause").disabled = false; }
}

// ---------- timeline ----------

function postRow(post, actions) {
  const detail = post.status === "publicado"
    ? [when(post.published_at), post.views != null ? ` · ${post.views} vistas` : ""].join("")
    : post.slot ? `Sale ${when(post.slot)}` : post.label;
  return el("li", {},
    post.thumb ? el("img", { src: post.thumb, alt: "" }) : el("img", { alt: "" }),
    el("div", { class: "post-info" },
      el("strong", {}, post.topic),
      el("span", { class: "format" }, post.formato_name || (post.format === "video" ? "Video" : "Carrusel")),
      el("span", { class: "muted" }, detail),
      post.last_error ? el("div", { class: "problem" }, post.last_error) : null),
    el("div", { class: "post-actions" }, actions));
}

function queueActions(post) {
  return [
    el("button", { class: "secondary", onclick: () => openPost(post.id) }, "Ver / editar"),
    publishNowButton(post),
    el("button", { class: "secondary", onclick: (e) => redo(post, e.target) }, "Rehacer"),
    el("button", { class: "danger", onclick: () => discard(post) }, "Descartar"),
  ];
}

function renderTimeline(data) {
  const creating = $("creating");
  creating.hidden = !data.creating;
  if (data.creating) {
    const at = STAGES.findIndex(([key]) => key === data.creating.stage);
    creating.replaceChildren(
      el("strong", {}, "Creando ahora"),
      el("div", { class: "stages" }, STAGES.map(([, label], i) =>
        el("span", { class: i < at ? "done" : i === at ? "now" : "" }, label))));
  }
  $("queue").replaceChildren(...data.queue.map((p) => postRow(p, queueActions(p))));
  $("queue-empty").hidden = data.queue.length > 0 || !!data.creating;
  $("published").replaceChildren(...data.published.map((p) => postRow(p, [
    el("button", { class: "secondary", onclick: () => openPost(p.id) }, "Ver"),
    p.tiktok_url ? el("a", { href: p.tiktok_url, target: "_blank", rel: "noopener" }, "TikTok") : null,
  ])));
  $("published-empty").hidden = data.published.length > 0;
  $("review-card").hidden = data.review.length === 0;
  $("review").replaceChildren(...data.review.map((p) => postRow(p, reviewActions(p))));
}

function reviewActions(post) {
  if (post.status === "publicando") {
    return [el("button", { class: "secondary", title: "Si el proceso se cortó y quedó en «Publicando…»",
      onclick: () => postAction(post, "mark-error", "¿Lo marco como error? Revisá en TikTok Studio si salió.") },
      "Marcar como error")];
  }
  return [
    el("button", { class: "secondary", onclick: () => openPost(post.id) }, "Ver / editar"),
    el("button", { class: "secondary", title: "Revisá antes en TikTok Studio que no se haya publicado",
      onclick: () => postAction(post, "requeue", `¿Vuelvo a poner «${post.topic}» en la cola? Revisá antes en TikTok Studio que no haya salido.`) },
      "Volver a la cola"),
    post.status === "error" ? publishNowButton(post) : null,
    el("button", { class: "danger", onclick: () => discard(post) }, "Descartar"),
  ];
}

function publishNowButton(post) {
  const question = post.status === "error"
    ? `¿Subo «${post.topic}» ya a TikTok? Antes me fijo en TikTok Studio que no haya salido.`
    : `¿Subo «${post.topic}» ya a TikTok, sin esperar el horario?`;
  return el("button", { class: "secondary", title: "Publicarlo ahora, sin esperar el horario",
    onclick: () => postAction(post, "publish-now", question) }, "Subir ahora");
}

async function postAction(post, action, question) {
  if (!confirm(question)) return;
  try { await api("POST", `/api/posts/${post.id}/${action}`); } catch (err) { alert(err.message); }
  refresh();
}

function renderActivity(entries) {
  $("activity").replaceChildren(...entries.map((e) =>
    el("li", { class: e.kind }, el("time", {}, when(e.at)), e.message)));
}

async function redo(post, button) {
  if (!confirm(`¿Escribo de nuevo los textos de «${post.topic}»? Tarda un minuto.`)) return;
  button.disabled = true; button.textContent = "Rehaciendo…";
  try { await api("POST", `/api/posts/${post.id}/redo`); }
  catch (err) { alert(err.message); }
  finally { refresh(); }
}

async function discard(post) {
  if (!confirm(`¿Descarto «${post.topic}»? Lo borro y armo otro para mantener el colchón.`)) return;
  try { await api("DELETE", `/api/posts/${post.id}`); } catch (err) { alert(err.message); }
  refresh();
}

// ---------- one post: see and edit ----------

async function openPost(id) {
  const post = await api("GET", `/api/posts/${id}`);
  const body = $("post-body");
  const isVideo = post.format === "video";
  const learned = post.deck.content !== undefined;  // a post of a learned formato: its content as JSON
  const slides = learned ? [] : isVideo ? post.deck.scenes : post.deck.slides;
  const contentField = learned
    ? el("textarea", { id: "edit-content", class: "code", rows: 10, disabled: !post.editable },
      JSON.stringify(post.deck.content, null, 2)) : null;
  const fields = learned ? [el("label", { for: "edit-content" }, `Contenido (formato «${post.formato_name}»)`), contentField]
    : isVideo ? sceneFields(slides, post.editable) : slides.map((s, i) => {
    const kind = s.type === "hook" ? "Gancho" : s.type === "cta" ? "Cierre" : `Slide ${i + 1}`;
    const inputs = s.type === "hook"
      ? [el("input", { "data-i": i, "data-k": "text", value: s.text || "", disabled: !post.editable })]
      : [el("input", { "data-i": i, "data-k": "title", value: s.title || "", placeholder: "Título", disabled: !post.editable }),
         el("textarea", { "data-i": i, "data-k": "body", rows: 2, placeholder: "Texto", disabled: !post.editable }, s.body || "")];
    return el("fieldset", { class: "slide-fields" }, el("legend", {}, kind), inputs);
  });
  const caption = el("textarea", { id: "edit-caption", rows: 3, disabled: !post.editable }, post.deck.caption || "");
  const tags = el("input", { id: "edit-tags", value: (post.deck.hashtags || []).join(" "), disabled: !post.editable });
  const error = el("p", { class: "problem", hidden: true });
  const save = el("button", { onclick: async () => {
    save.disabled = true; save.textContent = isVideo ? "Guardando y armando el video…" : "Guardando y armando slides…";
    const edited = slides.map(() => ({}));
    body.querySelectorAll("[data-i]").forEach((f) => { edited[f.dataset.i][f.dataset.k] = f.value; });
    try {
      const content = learned ? JSON.parse(contentField.value) : undefined;
      await api("PUT", `/api/posts/${id}`, { slides: edited, caption: caption.value, hashtags: tags.value, content });
      $("post-dialog").close(); refresh();
    } catch (err) {
      error.hidden = false; error.textContent = err.message;
      save.disabled = false; save.textContent = "Guardar cambios";
    }
  } }, "Guardar cambios");
  const music = post.editable ? await soundPicker(post) : null;
  body.replaceChildren(...[
    el("h2", {}, post.topic),
    el("p", { class: "muted" }, post.slot ? `Sale ${when(post.slot)}` : post.label),
    isVideo && post.video
      ? el("video", { class: "video", src: post.video, controls: true, playsinline: true })
      : el("div", { class: "slides" }, post.slides.map((src) => el("img", { src, alt: "" }))),
    music,
    fields,
    el("label", { for: "edit-caption" }, "Descripción"), caption,
    el("label", { for: "edit-tags" }, "Hashtags"), tags,
    error,
    post.editable ? el("div", { class: "dialog-actions" }, save) : null,
  ].flat().filter(Boolean));
  $("post-dialog").showModal();
}

// The music of one post: for a video, the sound inside it (changing it renders the video again); for a carousel,
// the TikTok sound it goes out with.
async function soundPicker(post) {
  const sounds = await api("GET", "/api/sounds");
  const isVideo = post.sound.kind === "video";
  const names = isVideo ? sounds.video.map((s) => s.name) : sounds.tiktok.map((s) => s.name);
  const auto = `Automática${post.sound.now && !post.sound.chosen ? ` (ahora: ${post.sound.now})` : ""}`;
  const select = el("select", { id: "edit-sound" }, el("option", { value: "" }, auto),
    ...names.map((n) => el("option", { value: n, selected: n === post.sound.chosen }, n)));
  const note = el("span", { class: "muted" });
  select.addEventListener("change", async () => {
    select.disabled = true;
    note.textContent = isVideo ? " Armando el video con la música nueva…" : " Guardando…";
    try {
      await api("PUT", `/api/posts/${post.id}/sound`, { name: select.value || null });
      $("post-dialog").close(); refresh(); openPost(post.id);
    } catch (err) { note.textContent = ` ${err.message}`; select.disabled = false; }
  });
  return [el("label", { for: "edit-sound" }, isVideo ? "Música del video" : "Sonido de TikTok"),
    el("div", { class: "inline-form" }, select, note),
    names.length ? null : el("p", { class: "hint" }, isVideo ? "Subí sonidos en Ajustes → Música." : "Agregá sonidos de TikTok en Ajustes → Música.")];
}

const SCENE_NAMES = { tipeado: "Gancho tipeado", frase_imagen: "Frase", cierre: "Cierre" };
const STYLE_NAMES = { limpio: "limpio", resaltado: "resaltado", foco: "foco de luz" };

function sceneFields(scenes, editable) {
  return scenes.map((s, i) => {
    const legend = s.type === "frase_imagen"
      ? `${SCENE_NAMES[s.type]} ${i} · ${STYLE_NAMES[s.estilo] || s.estilo}` : SCENE_NAMES[s.type] || s.type;
    const input = s.type === "cierre"
      ? el("p", { class: "muted" }, "La marca de Ajustes → Marca")
      : el("input", { "data-i": i, "data-k": "text", value: s.text || "", disabled: !editable });
    return el("fieldset", { class: "slide-fields" }, el("legend", {}, legend), input);
  });
}

// ---------- one of yours ----------

let picked = [];

async function openMine() {
  picked = [];
  $("mine-error").hidden = true;
  const [images, kinds] = await Promise.all([api("GET", "/api/images"), api("GET", "/api/formatos")]);
  $("mine-format").replaceChildren(...kinds.formatos.filter((f) => f.active || f.builtin).map((f) =>
    el("option", { value: f.id }, f.builtin ? f.name : `${f.name} (${f.images || 0} fotos)`)));
  const grid = $("mine-images");
  grid.replaceChildren(...images.map((img) => {
    const button = el("button", { type: "button", title: img.description || img.name, onclick: () => {
      const at = picked.indexOf(img.name);
      if (at >= 0) picked.splice(at, 1); else picked.push(img.name);
      drawPicks();
    } }, el("img", { src: img.url, alt: img.description || img.name, loading: "lazy" }),
      img.used_in.length ? el("span", { class: "used" }, "usada") : null);
    button.dataset.name = img.name;
    return button;
  }));
  if (!images.length) grid.replaceChildren(el("p", { class: "muted" }, "No hay fotos en la biblioteca."));
  $("mine-dialog").showModal();
}

function drawPicks() {
  $("mine-images").querySelectorAll("button").forEach((b) => {
    const at = picked.indexOf(b.dataset.name);
    b.classList.toggle("on", at >= 0);
    b.querySelector(".order")?.remove();
    if (at >= 0) b.prepend(el("span", { class: "order" }, String(at + 1)));
  });
}

async function submitMine(event) {
  event.preventDefault();
  const submit = $("mine-submit");
  submit.disabled = true; submit.textContent = "Armándolo… (tarda un minuto)";
  try {
    await api("POST", "/api/posts", { topic: $("mine-topic").value, notes: $("mine-notes").value, images: picked,
                                      formato: $("mine-format").value });
    $("mine-dialog").close();
    $("mine-form").reset();
    refresh();
  } catch (err) {
    $("mine-error").hidden = false; $("mine-error").textContent = err.message;
  } finally {
    submit.disabled = false; submit.textContent = "Armarlo y mandarlo a la cola";
  }
}

// ---------- polling ----------

async function refresh() {
  try {
    const [wormData, timeline, activity] = await Promise.all([
      api("GET", "/api/worm"), api("GET", "/api/timeline"), api("GET", "/api/activity?n=40")]);
    renderWorm(wormData);
    renderTimeline(timeline);
    renderActivity(activity);
  } catch (err) {
    $("sentence").textContent = "No me puedo comunicar con el servidor de MediaWorm.";
  }
}

$("pause").addEventListener("click", togglePause);
$("knobs").addEventListener("submit", saveKnobs);
$("knobs").addEventListener("input", () => { knobsDirty = true; });
$("add-time").addEventListener("click", () => { $("times").append(timeInput()); knobsDirty = true; });
$("add-mine").addEventListener("click", openMine);
$("mine-form").addEventListener("submit", submitMine);

// ---------- tabs ----------

const TABS = ["gusano", "formatos", "resultados", "fotos", "ajustes"];
const onShow = {};  // tab → what to load when it's shown (screens.js fills it)
let tab = "gusano";

function showTab() {
  tab = TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "gusano";
  for (const name of TABS) $(`screen-${name}`).hidden = name !== tab;
  document.querySelectorAll(".tabs a").forEach((a) => a.classList.toggle("active", a.dataset.tab === tab));
  (onShow[tab] || refresh)();
}

window.addEventListener("hashchange", showTab);
setInterval(() => { if (!document.hidden && tab === "gusano") refresh(); }, POLL_MS);
