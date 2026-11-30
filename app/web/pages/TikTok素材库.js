// TikTok素材库 · 只做两件事：把采集台下载的封面摆出来，点开看大图。
// 不加筛选、规律、案例、商品卡、导出；原片不落盘，播放入口去 TikTok。
const API = "/api/v1/m6";

const state = {
  items: [],
  total: 0,
  q: "",
  viewList: [],
  viewId: null,
};

const $ = (sel, root = document) => root.querySelector(sel);

const ICONS = {
  alert: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2.5 20h19L12 3Z"/><path d="M12 9v5"/><circle cx="12" cy="17.2" r=".8"/></svg>',
  external: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6"/><path d="M20 4 10.5 13.5"/><path d="M18 14v6H4V6h6"/></svg>',
};

function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function fmt(value) {
  if (value == null || value === "" || Number.isNaN(Number(value))) return "—";
  const num = Number(value);
  if (num >= 100000000) return `${(num / 100000000).toFixed(1)}亿`;
  if (num >= 10000) {
    const wan = num / 10000;
    return `${wan >= 100 ? Math.round(wan) : wan.toFixed(1)}万`;
  }
  return num.toLocaleString("zh-CN");
}

function dur(value) {
  const sec = Number(value);
  if (!value || !Number.isFinite(sec) || sec <= 0) return "";
  return `${Math.floor(sec / 60)}:${String(Math.round(sec % 60)).padStart(2, "0")}`;
}

function stamp(value) {
  return value ? String(value).slice(0, 10) : "—";
}

function initial(name) {
  const clean = String(name || "?").replace(/[^a-zA-Z0-9]/g, "");
  return esc(clean.slice(0, 1).toUpperCase() || "?");
}

function missing(label = "文件不在本地") {
  return `<div class="ttl-missing">${ICONS.alert}<b>缺封面</b><span>${esc(label)}</span></div>`;
}

async function getJSON(path) {
  const resp = await fetch(path, { cache: "no-store" });
  const body = await resp.json().catch(() => null);
  if (!resp.ok || !body || body.ok === false) {
    const err = body && body.error ? body.error : {};
    throw new Error(err.message || err.hint || `接口返回 ${resp.status}`);
  }
  return body;
}

/* ---------------------------------------------------------------- 列表 */

function visible() {
  const q = state.q.trim().toLowerCase();
  if (!q) return state.items;
  return state.items.filter((item) =>
    [item.title, item.author_name, item.author_handle]
      .map((v) => String(v || ""))
      .join(" ")
      .toLowerCase()
      .includes(q));
}

function tile(item) {
  const title = item.title || "（无标题）";
  const length = dur(item.duration_s);
  return `
    <button class="ttl-tile" type="button" data-id="${item.id}" aria-label="查看：${esc(title.slice(0, 40))}">
      <div class="ttl-media">
        <img src="${API}/video_cover?id=${item.id}" alt="" loading="lazy" decoding="async" />
        ${length ? `<span class="ttl-dur">${length}</span>` : ""}
        <span class="ttl-hover">${esc(title)}</span>
      </div>
    </button>`;
}

function skeleton() {
  return Array.from({ length: 12 }, () => `
    <div class="ttl-tile skel"><div class="ttl-media"></div></div>`).join("");
}

function render() {
  const list = visible();
  $("#count").innerHTML = state.q.trim()
    ? `<b>${list.length}</b> / ${state.items.length} 张`
    : `<b>${state.items.length}</b> 张`;

  const missingMeta = state.total - state.items.length;
  $("#note").textContent = missingMeta > 0
    ? `采集台已下载 ${state.items.length} 张封面 · ${state.total} 条快照中 ${missingMeta} 条无本地图`
    : `采集台已下载 ${state.items.length} 张封面`;

  if (!list.length) {
    $("#grid").innerHTML = "";
    $("#empty").hidden = false;
    return;
  }
  $("#empty").hidden = true;
  $("#grid").innerHTML = list.map(tile).join("");
}

/* ---------------------------------------------------------------- 大图 */

function viewerEntry(item, index, total) {
  const title = item.title || "（无标题）";
  const length = dur(item.duration_s);
  const meta = [length, item.plays ? `${fmt(item.plays)} 播放` : "", `采集 ${stamp(item.collected_at)}`]
    .filter(Boolean).join(" · ");
  return `
    <figure class="ttl-figure" data-id="${item.id}">
      ${item.cover_exists
        ? `<img src="${API}/video_cover?id=${item.id}" alt="" />`
        : missing("采集时没下载到封面，按实留白")}
      <figcaption class="ttl-figure-info">
        <div class="ttl-who">
          <span class="ttl-ava">${initial(item.author_handle || item.author_name)}</span>
          <b>@${esc(item.author_handle || item.author_name || "unknown")}</b>
          <span>${esc(item.author_name || "")}</span>
        </div>
        ${meta ? `<p class="ttl-view-meta">${esc(meta)}</p>` : ""}
        <p class="ttl-view-title">${esc(title)}</p>
        <div class="ttl-view-actions">
          ${item.url
            ? `<a class="ttl-open" href="${esc(item.url)}" target="_blank" rel="noopener">在 TikTok 看原片 ${ICONS.external}</a>`
            : `<span class="ttl-open" style="background:#2a2a2e">无原片链接</span>`}
          <span class="ttl-index">${index + 1} / ${total}</span>
        </div>
      </figcaption>
    </figure>`;
}

function updateArrows() {
  const idx = state.viewList.findIndex((x) => Number(x.id) === Number(state.viewId));
  $("#btn-prev").disabled = idx <= 0;
  $("#btn-next").disabled = idx < 0 || idx >= state.viewList.length - 1;
}

function showViewer(id) {
  const source = visible().length ? visible() : state.items;
  const index = source.findIndex((x) => Number(x.id) === Number(id));
  if (index < 0) return;
  state.viewList = source;
  state.viewId = Number(source[index].id);
  $("#viewer-stage").innerHTML = viewerEntry(source[index], index, source.length);
  $("#viewer").hidden = false;
  document.body.style.overflow = "hidden";
  updateArrows();
}

function closeViewer() {
  $("#viewer").hidden = true;
  $("#viewer-stage").innerHTML = "";
  state.viewId = null;
  document.body.style.overflow = "";
  if (location.hash.startsWith("#item-")) history.replaceState(null, "", location.pathname + location.search);
}

function step(delta) {
  const index = state.viewList.findIndex((x) => Number(x.id) === Number(state.viewId));
  const next = state.viewList[index + delta];
  if (!next) return;
  state.viewId = Number(next.id);
  $("#viewer-stage").innerHTML = viewerEntry(next, index + delta, state.viewList.length);
  updateArrows();
}

/* ---------------------------------------------------------------- 载入 */

async function load() {
  $("#grid").innerHTML = skeleton();
  $("#count").textContent = "—";
  $("#note").textContent = "正在读本机素材…";
  $("#empty").hidden = true;

  try {
    const body = await getJSON(`${API}/video_items?page=1&size=500&sort=collected_at&order=desc`);
    const rows = Array.isArray(body.data) ? body.data : [];
    state.total = Number(body.meta && body.meta.total) || rows.length;
    state.items = rows
      .filter((item) => item.cover_exists)
      .sort((a, b) => Number(b.id) - Number(a.id));
    render();
    if (location.hash.startsWith("#item-")) showViewer(location.hash.slice(6));
  } catch (err) {
    $("#grid").innerHTML = "";
    $("#note").textContent = `读取失败：${err.message}`;
    $("#empty").hidden = false;
    $("#empty").querySelector("h3").textContent = "素材库没读出来";
    $("#empty").querySelector("p").textContent = err.message;
    $("#btn-clear").hidden = true;
  }
}

/* ---------------------------------------------------------------- 交互 */

function bind() {
  $("#grid").addEventListener("click", (ev) => {
    const node = ev.target.closest(".ttl-tile[data-id]");
    if (node) showViewer(node.dataset.id);
  });
  $("#grid").addEventListener("error", (ev) => {
    if (!(ev.target instanceof HTMLImageElement)) return;
    ev.target.insertAdjacentHTML("afterend", missing());
    ev.target.remove();
  }, true);

  let timer = 0;
  $("#q").addEventListener("input", (ev) => {
    const value = ev.target.value;
    window.clearTimeout(timer);
    timer = window.setTimeout(() => { state.q = value; render(); }, 220);
  });
  $("#btn-clear").addEventListener("click", () => {
    state.q = "";
    $("#q").value = "";
    render();
    $("#q").focus();
  });

  $("#viewer").addEventListener("click", (ev) => {
    if (ev.target.closest("[data-close]") || ev.target.closest("#btn-close")) closeViewer();
  });
  $("#viewer-stage").addEventListener("error", (ev) => {
    if (!(ev.target instanceof HTMLImageElement)) return;
    ev.target.insertAdjacentHTML("afterend", missing("采集时没下载到封面，按实留白"));
    ev.target.remove();
  }, true);
  $("#btn-prev").addEventListener("click", () => step(-1));
  $("#btn-next").addEventListener("click", () => step(1));

  document.addEventListener("keydown", (ev) => {
    if (!/INPUT|TEXTAREA/.test(document.activeElement.tagName)) {
      if (ev.key === "/") { ev.preventDefault(); $("#q").focus(); return; }
    }
    if ($("#viewer").hidden) return;
    if (ev.key === "Escape") closeViewer();
    else if (ev.key === "ArrowLeft") step(-1);
    else if (ev.key === "ArrowRight") step(1);
  });
  window.addEventListener("hashchange", () => {
    if (location.hash.startsWith("#item-")) showViewer(location.hash.slice(6));
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => { bind(); load(); });
} else {
  bind();
  load();
}
