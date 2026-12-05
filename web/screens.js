// The secondary screens: Resultados, Fotos and Ajustes. Uses the helpers in app.js ($, el, api, when, onShow).
"use strict";

const fmt = (n) => (n === null || n === undefined ? "–" : Number(n).toLocaleString("es-AR"));

function flash(id, text, ms = 2500) {
  const node = $(id);
  node.textContent = text; node.hidden = false;
  clearTimeout(node._timer);
  node._timer = setTimeout(() => { node.hidden = true; }, ms);
}

// ---------- Formatos ----------

let huntTimer = null;
const KIND = { carrusel: "Carrusel", video: "Video" };

async function loadFormatos() {
  const data = await api("GET", "/api/formatos");
  const job = data.trends.job;
  const running = job.state === "running";
  $("hunt-now").disabled = running;
  $("hunt-now").textContent = running ? "Mirando TikTok…" : "Buscar tendencias ahora";
  const last = data.trends.last_hunt ? `La última búsqueda fue ${when(data.trends.last_hunt)}` : "Todavía no busqué tendencias";
  $("hunt-status").className = job.state === "error" && !running ? "problem" : "muted";
  $("hunt-status").textContent = running
    ? "Estoy mirando TikTok con tu Chrome y diseñando un formato (tarda 10 a 20 minutos)…"
    : job.state === "error" ? `La última búsqueda falló: ${job.message || ""}`
    : `${last}${job.message ? `: ${job.message}` : "."} ${data.trends.enabled ? "" : "Está apagado en Ajustes → Tendencias."}`;
  clearTimeout(huntTimer);
  if (running) huntTimer = setTimeout(() => { if (tab === "formatos") loadFormatos(); }, POLL_MS * 2);
  $("formatos").replaceChildren(...data.formatos.map((f) => formatoCard(f, f.id === data.next)));
}

function formatoCard(f, next) {
  const ref = f.reference || {};
  const origin = f.builtin ? el("span", { class: "muted" }, "De fábrica")
    : el("span", { class: "muted" }, "De ",
      el("a", { href: ref.url, target: "_blank", rel: "noopener" }, `un video de @${ref.author || "?"}`),
      ref.views ? ` (${fmt(ref.views)} vistas)` : "", f.created ? ` · aprendido ${when(f.created)}` : "");
  const toggle = el("label", { class: "check" },
    el("input", { type: "checkbox", checked: f.active, onchange: (e) => setFormato(f, e.target.checked) }), "En rotación");
  return el("article", { class: `formato${f.active ? "" : " off"}` },
    f.previews.length ? el("div", { class: "previews" }, f.previews.slice(0, 4).map((src) => el("img", { src, alt: "" }))) : null,
    el("div", { class: "formato-info" },
      el("strong", {}, f.name), next && f.active ? el("span", { class: "format" }, "Sale el próximo") : null,
      el("div", { class: "muted" }, `${KIND[f.kind] || f.kind}${f.size ? ` ${f.size}` : ""} · usado ${f.uses} ${f.uses === 1 ? "vez" : "veces"}${f.sound ? " · con su música" : ""}`),
      el("p", {}, f.description || ""),
      f.idea ? el("p", { class: "muted" }, `Por qué pega: ${f.idea}`) : null,
      origin,
      f.retired && !f.active ? el("p", { class: "muted" }, `Retirado: ${f.retired}`) : null,
      el("div", { class: "post-actions" }, toggle,
        f.builtin ? null : el("button", { class: "link", onclick: () => rebrandFormato(f) }, "Aplicar la marca"),
        f.builtin ? null : el("button", { class: "link danger-link", onclick: () => deleteFormato(f) }, "Borrar"))));
}

async function rebrandFormato(f) {
  if (!confirm(`¿Rediseño «${f.name}» con tu marca (logo, colores, tipografías)? Tarda unos minutos y después rehago sus posts en cola.`)) return;
  try { await api("POST", `/api/formatos/${f.id}/rebrand`); flash("hunt-status", "Rediseñando con tu marca…", 5000); }
  catch (err) { alert(err.message); }
}

async function setFormato(f, active) {
  try { await api("PUT", `/api/formatos/${f.id}`, { active }); } catch (err) { alert(err.message); }
  loadFormatos();
}

async function deleteFormato(f) {
  if (!confirm(`¿Borro el formato «${f.name}»? Si solo querés que no salga más, apagalo.`)) return;
  try { await api("DELETE", `/api/formatos/${f.id}`); } catch (err) { alert(err.message); }
  loadFormatos();
}

$("hunt-now").addEventListener("click", async () => {
  if (!confirm("¿Miro ahora qué pega en TikTok? Uso tu Chrome y tarda 10 a 20 minutos.")) return;
  try { await api("POST", "/api/formatos/hunt"); } catch (err) { alert(err.message); }
  loadFormatos();
});

// ---------- Resultados ----------

let metricsTimer = null;

async function loadResults() {
  const data = await api("GET", "/api/results");
  const t = data.totals;
  const tiles = [
    ["Publicadas", fmt(t.published)], ["Publicadas hoy", fmt(t.published_today)], ["En la cola", fmt(t.ready)],
    ["Vistas", fmt(t.views)], ["Vistas por post", fmt(t.views_per_post)], ["Me gusta", fmt(t.likes)],
    ["Interacción", t.engagement === null ? "–" : `${t.engagement.toLocaleString("es-AR")} %`],
  ];
  $("totals").replaceChildren(...tiles.map(([label, value]) =>
    el("div", { class: "tile" }, el("span", { class: "muted" }, label), el("strong", {}, value))));

  const job = data.job;
  const running = job.state === "running";
  $("refresh-metrics").disabled = running;
  $("refresh-metrics").textContent = running ? "Leyendo…" : "Actualizar métricas";
  $("metrics-status").className = job.state === "error" && !running ? "problem" : "muted";
  $("metrics-status").textContent = running
    ? "Estoy leyendo las métricas en TikTok Studio con tu Chrome (tarda uno o dos minutos)…"
    : job.state === "error" ? `La última lectura falló: ${job.message || ""}`
    : data.read_at ? `Métricas de toda la cuenta (${data.per_post.length} publicaciones) leídas ${when(data.read_at)}. Interacción = (me gusta + comentarios) / vistas.`
    : "Todavía no leí las métricas: tocá Actualizar métricas.";
  clearTimeout(metricsTimer);
  if (running) metricsTimer = setTimeout(() => { if (tab === "resultados") loadResults(); }, POLL_MS);

  renderChart(data.per_post);
  const rows = data.posts;
  $("results-empty").hidden = rows.length > 0;
  $("results-table").replaceChildren(
    el("thead", {}, el("tr", {}, ["Tema", "Estado", "Fecha", "Sonido", "Vistas", "Me gusta", "Coment.", ""].map((h) => el("th", {}, h)))),
    el("tbody", {}, rows.map((p) => el("tr", {},
      el("td", {}, p.topic), el("td", {}, p.label), el("td", {}, when(p.published_at || p.created)),
      el("td", {}, p.sound || ""),
      ...["views", "likes", "comments"].map((k) => el("td", { class: "num" }, p.metrics ? fmt(p.metrics[k]) : "")),
      el("td", {}, p.tiktok_url ? el("a", { href: p.tiktok_url, target: "_blank", rel: "noopener" }, "Abrir") : "")))));
}

function renderChart(rows) {
  $("chart-card").hidden = rows.length === 0;
  const max = Math.max(1, ...rows.map((r) => r.views));
  $("chart").replaceChildren(...rows.map((r) => {
    const day = r.date ? `${Number(r.date.slice(8, 10))}/${Number(r.date.slice(5, 7))}` : r.date_text;
    const label = `${day} · ${r.description.slice(0, 40)}`;
    return el("div", { class: "bar-row", title: `${label}: ${fmt(r.views)} vistas` },
      el("span", { class: "bar-label" }, label),
      el("span", { class: "bar-track" }, el("span", { class: "bar", style: `width:${(r.views / max) * 100}%` })),
      el("span", { class: "num" }, fmt(r.views)));
  }));
}

$("refresh-metrics").addEventListener("click", async () => {
  try { await api("POST", "/api/metrics/refresh"); } catch (err) { alert(err.message); }
  loadResults();
});

// ---------- Fotos ----------

async function loadPhotos() {
  const [images, settings] = await Promise.all([api("GET", "/api/images"), api("GET", "/api/photos")]);
  $("library-count").textContent = `(${images.length})`;
  $("library").replaceChildren(...images.map(photoCard));
  if (!images.length) $("library").replaceChildren(el("p", { class: "muted" }, "No hay fotos todavía."));
  $("auto-search").checked = settings.auto_search;
  renderBoards(settings.boards);
}

function photoCard(img) {
  const pin = img.pin ? el("a", { href: `https://www.pinterest.com/pin/${img.pin}/`, target: "_blank", rel: "noopener" }, "pin") : null;
  const used = img.used_in.length ? `usada en ${img.used_in.length}` : "sin usar";
  return el("figure", { class: "photo" },
    el("img", { src: img.url, alt: img.description || img.name, loading: "lazy", title: img.description || img.name }),
    el("figcaption", {},
      el("span", { class: img.used_in.length ? "" : "muted" }, used),
      img.source ? el("span", { class: "muted", title: img.source }, img.source.split(":")[0]) : null,
      pin,
      el("button", { class: "link danger-link", onclick: () => deleteImage(img) }, "Borrar")));
}

async function deleteImage(img) {
  if (!confirm(`¿Borro ${img.name} de la biblioteca?`)) return;
  try { await api("DELETE", `/api/images/${encodeURIComponent(img.name)}`); } catch (err) { alert(err.message); }
  loadPhotos();
}

function renderBoards(boards) {
  $("boards").replaceChildren(...boards.map((b) => el("li", {},
    el("a", { href: b.url, target: "_blank", rel: "noopener" }, b.url.replace(/^https?:\/\/(www\.)?/, "")),
    el("span", { class: "muted" }, b.last_sync ? ` · revisado ${when(b.last_sync)}` : " · todavía no lo revisé"),
    el("button", { class: "link danger-link", onclick: () => removeBoard(b.url) }, "Quitar"))));
  if (!boards.length) $("boards").replaceChildren(el("li", { class: "muted" }, "No hay tableros."));
  $("sync-boards").disabled = boards.length === 0;
}

async function removeBoard(url) {
  if (!confirm("¿Quito este tablero? Las fotos que ya bajé quedan en la biblioteca.")) return;
  try { renderBoards((await api("DELETE", `/api/photos/boards?url=${encodeURIComponent(url)}`)).boards); }
  catch (err) { alert(err.message); }
}

async function uploadFiles(files, path) {
  const saved = [];
  for (const file of files) {
    const res = await fetch(`${path}?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(`${file.name}: ${data.detail || res.status}`);
    saved.push(data.name);
  }
  return saved;
}

$("upload-images").addEventListener("change", async (e) => {
  try {
    const saved = await uploadFiles([...e.target.files], "/api/images/upload");
    flash("library-message", `Agregué ${saved.length} ${saved.length === 1 ? "foto" : "fotos"}.`);
  } catch (err) { alert(err.message); }
  e.target.value = "";
  loadPhotos();
});

$("auto-search").addEventListener("change", async (e) => {
  try { await api("PUT", "/api/photos", { auto_search: e.target.checked }); } catch (err) { alert(err.message); loadPhotos(); }
});

$("board-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    renderBoards((await api("POST", "/api/photos/boards", { url: $("board-url").value })).boards);
    $("board-url").value = "";
  } catch (err) { alert(err.message); }
});

$("sync-boards").addEventListener("click", async () => {
  try {
    renderBoards((await api("POST", "/api/photos/sync")).boards);
    alert("Listo: reviso los tableros en la próxima pasada (en unos minutos).");
  } catch (err) { alert(err.message); }
});

$("links-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = $("links-submit");
  button.disabled = true; button.textContent = "Bajando…";
  try {
    const results = await api("POST", "/api/images/links", { links: $("links").value.split("\n") });
    $("links-result").replaceChildren(...results.map((r) => el("li", { class: r.error ? "error" : "" },
      r.error ? `${r.link}: ${r.error}` : `Guardada: ${r.name}`)));
    if (results.every((r) => !r.error)) $("links").value = "";
    loadPhotos();
  } catch (err) { alert(err.message); }
  finally { button.disabled = false; button.textContent = "Guardar fotos"; }
});

// ---------- Ajustes ----------

let settingsDirty = false;

function getPath(obj, path) { return path.split(".").reduce((o, k) => (o || {})[k], obj); }

function setPath(obj, path, value) {
  const keys = path.split(".");
  const last = keys.pop();
  keys.reduce((o, k) => (o[k] = o[k] || {}), obj)[last] = value;
}

async function loadSettings() {
  renderSettings(await api("GET", "/api/settings"));
}

function renderSettings(data) {
  $("s-video-sound").replaceChildren(...data.sounds.map((s) => el("option", { value: s.name },
    `${s.name}${s.duration ? ` (${Math.round(s.duration)} s)` : ""}`)));
  $("brand-logo").hidden = !data.logo;
  if (data.logo) $("brand-logo").src = `${data.logo}?v=${Date.now()}`;
  $("s-mp3").replaceChildren(el("option", { value: "" }, "—"), ...data.options.mp3.map((n) => el("option", { value: n }, n)));
  const inherited = data.options.inherited_email ? `la de Windows (ahora ${data.options.inherited_email})` : "la de Windows";
  $("s-profile").replaceChildren(el("option", { value: "" }, inherited),
    ...(data.options.profiles || []).map((p) => el("option", { value: p.path }, `${p.email} — ${p.path}`)));
  $("s-slides").min = data.options.min_slides; $("s-slides").max = data.options.max_slides;
  const metrics = $("s-metrics");
  const hours = String(data.worm.metrics_every_hours);
  if (![...metrics.options].some((o) => o.value === hours)) metrics.append(el("option", { value: hours }, `Cada ${hours} horas`));
  document.querySelectorAll("#settings-form [data-path]").forEach((field) => {
    const value = getPath(data, field.dataset.path);
    if (field.type === "checkbox") field.checked = !!value;
    else if (Array.isArray(value)) field.value = value.join(field.dataset.lines ? "\n" : " ");
    else field.value = value ?? "";
  });
  $("sounds").replaceChildren(...data.music.sounds.map(soundRow));
  renderTask(data.task_installed, data.worm.pass_every_minutes);
  settingsDirty = false;
}

function soundRow(sound = { name: "", artist: "", active: true }) {
  const row = el("div", { class: "sound" },
    el("input", { type: "checkbox", title: "En uso", checked: sound.active, "data-k": "active" }),
    el("input", { value: sound.name, placeholder: "Sonido", "data-k": "name" }),
    el("input", { value: sound.artist, placeholder: "Artista", "data-k": "artist" }),
    el("button", { type: "button", title: "Sacar", onclick: () => { row.remove(); settingsDirty = true; } }, "✕"));
  return row;
}

function renderTask(installed, minutes) {
  $("task-status").textContent = installed
    ? `Tarea de Windows instalada: hago una pasada cada ${minutes} minutos mientras tu sesión está abierta.`
    : "La tarea de Windows no está instalada: sin ella no hago nada solo.";
  $("task-status").className = installed ? "hint" : "warning";
  $("task-toggle").textContent = installed ? "Quitar la tarea" : "Instalar la tarea";
  $("task-toggle").dataset.installed = installed ? "1" : "";
}

function collectSettings() {
  const body = {};
  document.querySelectorAll("#settings-form [data-path]").forEach((field) => {
    let value = field.type === "checkbox" ? field.checked : field.value;
    if (field.type === "number" || field.id === "s-metrics") value = Number(value);
    if (field.dataset.lines) value = value.split("\n").map((v) => v.trim()).filter(Boolean);
    setPath(body, field.dataset.path, value);
  });
  body.music.sounds = [...$("sounds").querySelectorAll(".sound")].map((row) => ({
    name: row.querySelector("[data-k=name]").value,
    artist: row.querySelector("[data-k=artist]").value,
    active: row.querySelector("[data-k=active]").checked,
  })).filter((s) => s.name.trim());
  return body;
}

$("settings-form").addEventListener("input", () => { settingsDirty = true; });
$("settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = $("settings-save");
  button.disabled = true;
  try {
    renderSettings(await api("PUT", "/api/settings", collectSettings()));
    flash("settings-message", "Guardado");
  } catch (err) { alert(err.message); }
  finally { button.disabled = false; }
});

$("add-sound").addEventListener("click", () => { $("sounds").append(soundRow()); settingsDirty = true; });

$("upload-mp3").addEventListener("change", async (e) => {
  try {
    const [name] = await uploadFiles([...e.target.files], "/api/music/upload");
    const keep = collectSettings();
    await loadSettings();
    $("s-mp3").value = name || keep.music.mp3;
    settingsDirty = true;
    flash("settings-message", `Subí ${name}: guardá para usarlo`, 4000);
  } catch (err) { alert(err.message); }
  e.target.value = "";
});

$("upload-sound").addEventListener("change", async (e) => {
  try {
    const [name] = await uploadFiles([...e.target.files], "/api/sounds/upload");
    const keep = collectSettings();
    await loadSettings();
    $("s-video-sound").value = name || keep.video.sound;
    settingsDirty = true;
    flash("settings-message", `Subí ${name}: guardá para que sea el de todos los videos`, 4000);
  } catch (err) { alert(err.message); }
  e.target.value = "";
});

$("upload-logo").addEventListener("change", async (e) => {
  try {
    const file = e.target.files[0];
    const res = await fetch(`/api/brand/logo?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || res.status);
    $("brand-logo").hidden = false; $("brand-logo").src = `${data.logo}?v=${Date.now()}`;
    flash("settings-message", "Cambié el logo", 3000);
  } catch (err) { alert(err.message); }
  e.target.value = "";
});

$("task-toggle").addEventListener("click", async () => {
  const installed = !!$("task-toggle").dataset.installed;
  if (installed && !confirm("¿Quito la tarea de Windows? Sin ella no publico ni creo nada solo.")) return;
  $("task-toggle").disabled = true;
  try {
    const answer = await api(installed ? "DELETE" : "POST", "/api/task");
    renderTask(answer.installed, Number($("s-pass").value));
  } catch (err) { alert(err.message); }
  finally { $("task-toggle").disabled = false; }
});

function serverMessage(text) {
  $("server-message").textContent = text;
  $("server-message").hidden = false;
}

$("server-restart").addEventListener("click", async () => {
  if (settingsDirty && !confirm("Hay ajustes sin guardar y se pierden al reiniciar. ¿Reinicio igual?")) return;
  $("server-restart").disabled = $("server-stop").disabled = true;
  try { await api("POST", "/api/server/restart"); } catch (err) { alert(err.message); return; }
  serverMessage("Reiniciando…");
  await new Promise((r) => setTimeout(r, 1500));
  for (let i = 0; i < 60; i++) {
    try {
      if ((await fetch("/api/settings")).ok) { settingsDirty = false; location.reload(); return; }
    } catch { /* still down */ }
    await new Promise((r) => setTimeout(r, 1000));
  }
  serverMessage("No volvió a arrancar. Mirá data/tablero.log o abrila con abrir_tablero.ps1.");
});

$("server-stop").addEventListener("click", async () => {
  if (!confirm("¿Apago la app? Para volver a abrirla usá abrir_tablero.ps1 o start.ps1.")) return;
  try { await api("POST", "/api/server/stop"); } catch (err) { alert(err.message); return; }
  settingsDirty = false;
  $("server-restart").disabled = $("server-stop").disabled = true;
  serverMessage("Apagada. Podés cerrar esta pestaña.");
});

window.addEventListener("beforeunload", (e) => { if (settingsDirty) e.preventDefault(); });

onShow.formatos = loadFormatos;
onShow.resultados = loadResults;
onShow.fotos = loadPhotos;
onShow.ajustes = () => { if (!settingsDirty) loadSettings(); };
showTab();
