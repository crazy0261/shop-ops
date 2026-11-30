// ins素材库 · 只做一件事：把 ins 采集台的公开样本整理清楚（分批次、排热度、挑同图）
// 数据走 m5 参考库只读接口，不生成、不改图、不发布。
const API = "/api/v1/m5";
const WS = localStorage.getItem("wb_workspace") || "demo";

const state = {
  pane: "library",
  items: [],
  total: 0,
  offset: 0,
  limit: 48,
  collectionId: "",
  collections: [],
  dupGroups: [],
  detail: null,
  search: "",
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const ICONS = {
  heart: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.4S4.2 15.2 4.2 9.9A4.5 4.5 0 0 1 12 6.3a4.5 4.5 0 0 1 7.8 3.6C19.8 15.2 12 20.4 12 20.4z"/></svg>',
  comment: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 11.6a8 8 0 0 1-8 8H8l-4.2 3v-5.2A8 8 0 0 1 11.8 3.6h1.2A8 8 0 0 1 21 11.6z"/></svg>',
  carousel: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="3" width="14" height="14" rx="2"/><path d="M17 21H5a2 2 0 0 1-2-2V7"/></svg>',
  reel: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M8 3l3 5M14 3l3 5M3 8h18"/><path d="M11 11l4.5 2.6L11 16z"/></svg>',
};

function esc(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function fmt(value) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  const n = Number(value);
  if (n >= 10000) return `${(n / 10000).toFixed(1)}万`;
  return n.toLocaleString("zh-CN");
}

function day(value) {
  if (!value) return "—";
  return String(value).slice(0, 10);
}

const TYPE_LABEL = { image: "单图", carousel: "多图", reel: "Reels", video: "视频" };
function typeLabel(item) {
  return TYPE_LABEL[item.media_type] || item.media_type_label || "帖子";
}

function initial(handle) {
  return esc((handle || "?").replace(/[^a-zA-Z0-9\u4e00-\u9fa5]/g, "").slice(0, 1) || "?");
}

const RIGHTS_LABEL = { unknown: "未知", reference_only: "仅参考", licensed: "已授权", owned: "自有" };
const RIGHTS_CLASS = { unknown: "unk", reference_only: "ref", licensed: "own", owned: "own" };

function rightsBadge(item) {
  const key = item.rights_status || "unknown";
  return `<span class="ins-badge ${RIGHTS_CLASS[key] || ""}">${esc(RIGHTS_LABEL[key] || key)}</span>`;
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", "X-Workspace-Id": WS, ...(options.headers || {}) };
  const resp = await fetch(path.startsWith("/api/") ? path : `${API}${path}`, { cache: "no-store", ...options, headers });
  let payload = {};
  try { payload = await resp.json(); } catch (_) { /* 空响应按失败处理 */ }
  if (!resp.ok || payload.ok === false) {
    const err = payload.error || { code: `HTTP_${resp.status}`, message: "请求失败", hint: "" };
    const e = new Error(err.message || "请求失败");
    e.code = err.code; e.hint = err.hint;
    throw e;
  }
  return payload.data === undefined ? payload : payload.data;
}

function showError(err) {
  const box = $("#page-error");
  if (!err) { box.hidden = true; box.innerHTML = ""; return; }
  box.hidden = false;
  box.innerHTML = `<b>${esc(err.code || "E_ERROR")}</b> ${esc(err.message || err)}${err.hint ? ` · ${esc(err.hint)}` : ""}`;
}

/* ---------------------------------------------------------------- 统计 / 批次 */

function renderKpis(stats) {
  const rights = stats?.rights || {};
  const rows = [
    ["素材样本", fmt(stats?.items)],
    ["同图组", fmt(state.dupGroups.length)],
    ["仅参考", fmt(rights.reference_only)],
  ];
  $("#kpis").innerHTML = rows.map(([label, value]) => `<span class="ig-stat"><b>${esc(value)}</b>${esc(label)}</span>`).join("");
}

function fillCollections() {
  const sel = $("#f-collection");
  const current = String(state.collectionId || "");
  sel.innerHTML = `<option value="">全部批次</option>` + state.collections.map((c) =>
    `<option value="${esc(c.id)}">${esc(c.name || `批次 ${c.id}`)}（${fmt(c.item_count)}）</option>`).join("");
  sel.value = current;
}

/* ---------------------------------------------------------------- 素材网格 */

function tileImage(item) {
  return item.file_url
    ? `<img src="${esc(item.file_url)}" alt="" loading="lazy" />`
    : `<span class="noimg">未落本地图</span>`;
}

function typeMark(item) {
  if (item.media_type === "carousel") return ICONS.carousel;
  if (item.media_type === "reel") return ICONS.reel;
  return "";
}

function gridTile(item) {
  const m = item.metrics || {};
  const type = typeMark(item);
  return `<button class="ins-tile" data-id="${esc(item.id)}" type="button" title="@${esc(item.account_handle || "unknown")} · ${esc(typeLabel(item))}">
    ${tileImage(item)}
    ${type ? `<span class="il-mark">${type}</span>` : ""}
    <span class="ov"><span>${ICONS.heart}${fmt(m.likes)}</span><span>${ICONS.comment}${fmt(m.comments)}</span></span>
  </button>`;
}

function renderItems(reset) {
  const grid = $("#items");
  if (reset) {
    if (!state.items.length) {
      grid.innerHTML = `<div class="il-empty" style="grid-column:1/-1">
        <p>这里还没有素材。先去 ins 采集台抓一批公开样本，或者把筛选、搜索词放宽。</p>
        <a class="ig-btn primary small" href="/pages/Instagram参考库.html">去采集台抓一批</a>
      </div>`;
      $("#btn-more").hidden = true;
      $("#items-meta").textContent = "0 条";
      return;
    }
    grid.innerHTML = state.items.map(gridTile).join("");
  } else {
    grid.insertAdjacentHTML("beforeend", state.items.slice(-state.limit).map(gridTile).join(""));
  }
  $("#items-meta").textContent = `${state.items.length} / ${fmt(state.total)} 条`;
  $("#btn-more").hidden = state.items.length >= state.total;
}

function bindGrid() {
  $$("#items .ins-tile").forEach((node) => {
    if (node.dataset.bound === "1") return;
    node.dataset.bound = "1";
    node.addEventListener("click", () => openItem(node.dataset.id));
  });
}

async function loadItems(reset = true) {
  showError(null);
  if (reset) { state.offset = 0; state.items = []; }
  try {
    const params = new URLSearchParams({
      limit: String(state.limit),
      offset: String(state.offset),
      sort: $("#f-sort").value || "heat",
    });
    if (state.collectionId) params.set("collection_id", state.collectionId);
    if ($("#f-media").value) params.set("media_type", $("#f-media").value);
    if ($("#f-aspect").value) params.set("aspect", $("#f-aspect").value);
    if (state.search) params.set("q", state.search);

    const data = await api(`/reference_items?${params.toString()}`);
    state.total = Number(data.total || 0);
    const incoming = data.items || [];
    state.items = reset ? incoming : state.items.concat(incoming);
    state.offset = state.items.length;
    renderItems(reset);
    bindGrid();
  } catch (err) {
    showError(err);
  }
}

/* ---------------------------------------------------------------- 同图 */

function renderDuplicates() {
  const root = $("#dupes");
  if (!state.dupGroups.length) {
    root.innerHTML = `<div class="il-empty"><p>还没有同图。采集入库时会算 pHash，撞上的会在这里并排；现在一张都没有。</p></div>`;
    return;
  }
  root.innerHTML = state.dupGroups.map((g) => {
    const orig = g.original || {};
    const same = g.same_images || [];
    return `<div class="il-dup">
      <div class="orig">${dupCell(orig, true)}</div>
      <div class="same">${same.map((d) => dupCell(d, false)).join("")}</div>
    </div>`;
  }).join("");
  $$("#dupes .cell").forEach((node) => node.addEventListener("click", () => openItem(node.dataset.id)));
}

function dupCell(item, isOriginal) {
  const m = item.metrics || {};
  return `<div class="cell" data-id="${esc(item.id)}">
    <div class="shot">${item.file_url ? `<img src="${esc(item.file_url)}" alt="" loading="lazy" />` : `<div class="noimg">未落本地图</div>`}</div>
    <div class="who">${isOriginal ? `<span class="orig-tag">原图</span> ` : ""}#${esc(item.id)} · @${esc(item.account_handle || "未知")}</div>
    <div class="sub">赞 ${fmt(m.likes)} · ${day(item.posted_at)}</div>
    <div class="meta">${isOriginal ? "" : `<span class="dist">距离 ${esc(item.duplicate_distance == null ? "—" : item.duplicate_distance)}</span>`}
      ${rightsBadge(item)}</div>
  </div>`;
}

/* ---------------------------------------------------------------- 详情（只读） */

function closeModal() {
  $("#post-modal").classList.remove("open");
  $("#post-modal").setAttribute("aria-hidden", "true");
  document.body.style.overflow = "";
  state.detail = null;
}

async function openItem(id) {
  let item = state.items.find((x) => String(x.id) === String(id)) || state.detail;
  if (!item || String(item.id) !== String(id)) {
    try {
      item = await api(`/reference_item?id=${encodeURIComponent(id)}`);
    } catch (err) { showError(err); return; }
  }
  state.detail = item;
  const m = item.metrics || {};

  $("#post-media").innerHTML = item.file_url
    ? `<img src="${esc(item.file_url)}" alt="${esc(item.caption || item.post_id || "参考图")}" />`
    : `<div class="noimg">未落本地图：这条样本只存了文字指标</div>`;
  $("#post-side").innerHTML = `
    <div class="ins-post-head">
      <div class="ins-avatar">${initial(item.account_handle)}</div>
      <div class="who"><b>@${esc(item.account_handle || "unknown")}</b>
        <span>${item.account_followers ? `${fmt(item.account_followers)} 粉丝 · ` : ""}${esc(typeLabel(item))} · ${esc(item.aspect_label || "尺寸待补")}</span></div>
      <span class="spacer"></span>
      ${rightsBadge(item)}
      <button class="ig-btn small" data-close="1" type="button">关闭</button>
    </div>
    <div class="ins-post-body">
      <p class="ins-caption">${esc(item.caption || "（无文案）")}</p>
      <div class="ins-metrics">
        <span class="m">${ICONS.heart}<b>${fmt(m.likes)}</b></span>
        <span class="m">${ICONS.comment}<b>${fmt(m.comments)}</b></span>
      </div>
      <div class="ins-post-date">发布于 ${day(item.posted_at)} · 收藏和分享数 Instagram 不公开</div>
      <div class="ins-sec-title">基本信息</div>
      <div class="ins-kv">
        <span class="k">素材编号</span><span class="v">#${esc(item.id)}</span>
        <span class="k">帖子编号</span><span class="v">${esc(item.post_id || "—")}</span>
        <span class="k">原帖</span><span class="v"><a href="${esc(item.post_url || "#")}" target="_blank" rel="noopener">${esc(item.post_url || "—")}</a></span>
        <span class="k">尺寸</span><span class="v">${esc(item.width || "待补")} × ${esc(item.height || "待补")}${item.aspect_label ? ` · ${esc(item.aspect_label)}` : ""}</span>
        <span class="k">同图</span><span class="v">${item.duplicate_of_item_id ? `同 #${esc(item.duplicate_of_item_id)}（距离 ${esc(item.duplicate_distance == null ? "—" : item.duplicate_distance)}）` : "没有撞图"}</span>
      </div>
      <div class="ins-sec-title">版权</div>
      <p class="ig-help">${esc(item.rights_note || "公开样本默认仅参考，只能学结构。要改版权回 ins 采集台标清楚来源和时间。")}</p>
    </div>
    <div class="ins-post-foot">
      <a class="ig-btn small" href="${esc(item.post_url || "#")}" target="_blank" rel="noopener">打开原帖</a>
      <button class="ig-btn small" data-close="1" type="button">返回</button>
    </div>`;

  $("#post-modal").classList.add("open");
  $("#post-modal").setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  $$("#post-side [data-close]").forEach((b) => b.addEventListener("click", closeModal));
}

/* ---------------------------------------------------------------- 页签 / 事件 */

function setPane(name) {
  state.pane = name;
  $$(".ig-pane").forEach((pane) => { pane.hidden = pane.id !== `pane-${name}`; });
  $$("#lib-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.pane === name));
}

function debounce(fn, wait = 260) {
  let timer = 0;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), wait); };
}

async function boot() {
  try {
    const [stats, cols, dupes] = await Promise.all([
      api("/reference_stats").catch(() => ({})),
      api("/reference_collections").catch(() => ({ collections: [] })),
      api("/reference_duplicates").catch(() => ({ groups: [], count: 0 })),
    ]);
    state.collections = cols.collections || [];
    state.dupGroups = dupes.groups || [];
    fillCollections();
    await loadItems(true);
    renderKpis(stats);
    renderDuplicates();
    const deep = (location.hash.match(/post=(\d+)/) || [])[1];
    if (deep) openItem(deep);
  } catch (err) {
    showError(err);
  }
}

$("#lib-tabs").addEventListener("click", (ev) => {
  const btn = ev.target.closest("button[data-pane]");
  if (btn) setPane(btn.dataset.pane);
});
["#f-collection", "#f-media", "#f-aspect", "#f-sort"].forEach((sel) => {
  const node = $(sel);
  node.addEventListener("change", () => {
    state.collectionId = $("#f-collection").value;
    loadItems(true);
  });
});
$("#f-q").addEventListener("input", debounce((ev) => { state.search = ev.target.value.trim(); loadItems(true); }));
$("#btn-more").addEventListener("click", () => loadItems(false));
$("#btn-refresh").addEventListener("click", () => boot());
$("#post-modal").addEventListener("click", (ev) => { if (ev.target.dataset.close) closeModal(); });
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeModal(); });

boot();
