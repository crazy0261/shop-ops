// ins 采集台 · Instagram 原生版式前台。采集能力全部走后端 instaloader 采集器。
const API = "/api/v1/m5";

const state = {
  mode: "hashtag",
  view: "grid",
  pane: "samples",
  collections: [],
  collectionId: "",
  items: [],
  total: 0,
  offset: 0,
  limit: 48,
  taskId: null,
  taskTimer: null,
  taskTicks: 0,
  taskStart: 0,
  covers: new Map(),
  detail: null,
  dupGroups: [],
  dupLoaded: false,
  dupLoading: false,
  dupError: "",
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const ICONS = {
  heart: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.4S4.2 15.2 4.2 9.9A4.5 4.5 0 0 1 12 6.3a4.5 4.5 0 0 1 7.8 3.6C19.8 15.2 12 20.4 12 20.4z"/></svg>',
  comment: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 11.6a8 8 0 0 1-8 8H8l-4.2 3v-5.2A8 8 0 0 1 11.8 3.6h1.2A8 8 0 0 1 21 11.6z"/></svg>',
  share: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 3L10 14"/><path d="M21 3l-7 18-3.5-7L3 10.5 21 3z"/></svg>',
  bookmark: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h12v18l-6-4.5L6 21z"/></svg>',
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
  if (n >= 100000) return `${(n / 10000).toFixed(0)}万`;
  if (n >= 10000) return `${(n / 10000).toFixed(1)}万`;
  return n.toLocaleString("zh-CN");
}

function day(value) {
  if (!value) return "—";
  return String(value).slice(0, 10);
}

const TYPE_LABEL = { image: "单图", carousel: "多图", reel: "Reels" };
function typeLabel(item) {
  return TYPE_LABEL[item.media_type] || item.media_type_label || "帖子";
}

function initial(handle) {
  return esc((handle || "?").replace(/[^a-zA-Z0-9]/g, "").slice(0, 1) || "?");
}

async function api(path, options = {}) {
  const resp = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  let body = {};
  try { body = await resp.json(); } catch (_) { /* 空响应 */ }
  if (!resp.ok || body.ok === false) {
    const err = body.error || { code: `HTTP_${resp.status}`, message: "请求失败", hint: "" };
    const e = new Error(err.message || "请求失败");
    e.code = err.code; e.hint = err.hint; e.detail = err.detail;
    throw e;
  }
  return body.data === undefined ? body : body.data;
}

/* ---------------------------------------------------------------- 页签 */

function setPane(name) {
  state.pane = name;
  $$(".ig-pane").forEach((pane) => { pane.hidden = pane.id !== `pane-${name}`; });
  $$("#ig-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.pane === name));
  if (name === "collections") renderCollectionList();
  if (name === "duplicates" && !state.dupLoaded) loadDupes();
}

/* ---------------------------------------------------------------- 顶栏与主页头 */

function setChip(text, tone) {
  $("#session-chip").innerHTML = `<i></i>${esc(text)}`;
  $("#session-chip").dataset.tone = tone;
}

async function loadStatus() {
  try {
    const s = await api(`${API}/ig_status`);
    const note = $("#session-note");
    if (s.ready) {
      setChip(`已连 @${s.username}`, "ok");
      note.hidden = true;
      $("#onboard").hidden = true;
    } else {
      setChip("未连小号", "warn");
      note.hidden = false;
      note.innerHTML = `<b>还没连小号。</b>连上之后，顶栏的小圆点会变绿，采集才能跑。
        <span class="ig-note-sub">${esc(s.reason)}${s.session_exists ? "（会话文件在，但用户名没配）" : ""}</span>
        <button class="ig-link" id="note-guide" type="button">在这里连</button>`;
      const nb = $("#note-guide");
      if (nb) nb.addEventListener("click", openLogin);
    }
    const lu = $("#login-user");
    if (lu && s.username && !lu.value.trim()) lu.value = s.username;
    const helpBtn = $("#btn-session-help");
    if (helpBtn) helpBtn.textContent = s.ready ? "换小号" : "连小号";
  } catch (_) {
    setChip("连接出问题", "bad");
  }
}

function renderKpis(stats) {
  const items = stats.items || 0;
  const withImage = stats.with_image || 0;
  const rows = [
    { n: stats.collections || 0, label: "批", tip: `抓过几批，一共 ${fmt(items)} 条样本` },
    { n: withImage, label: "有原图", tip: items ? `覆盖 ${Math.round((withImage / items) * 100)}%` : "—" },
    { n: stats.duplicates || 0, label: "可能重复", tip: "画面相似，建议去重" },
    { n: (stats.rights || {}).reference_only || 0, label: "仅参考", tip: "不可直接发布" },
  ];
  $("#kpis").innerHTML = rows.map((r) => `
    <span class="ig-stat" title="${esc(r.tip)}"><b>${fmt(r.n)}</b>${r.label}</span>`).join("");
}

async function loadStats() {
  try { renderKpis(await api(`${API}/reference_stats`)); } catch (_) { /* 静默 */ }
}

/* ---------------------------------------------------------------- 同图（原 ins素材库） */

function dupCell(item, isOriginal) {
  const m = item.metrics || {};
  return `<div class="cell" data-dup-id="${esc(item.id)}">
    <div class="shot">${item.file_url ? `<img src="${esc(item.file_url)}" alt="" loading="lazy" />` : '<div class="noimg">未落本地图</div>'}</div>
    <div class="who">${isOriginal ? '<span class="orig-tag">原图</span> ' : ""}#${esc(item.id)} · @${esc(item.account_handle || "未知")}</div>
    <div class="sub">赞 ${fmt(m.likes)} · ${day(item.posted_at)}</div>
    <div class="meta">${isOriginal ? "" : `<span class="dist">距离 ${esc(item.duplicate_distance == null ? "—" : item.duplicate_distance)}</span>`}
      ${rightsBadge(item)}</div>
  </div>`;
}

function renderDuplicates() {
  const root = $("#duplicates");
  if (!root) return;
  if (state.dupLoading) {
    root.innerHTML = '<div class="il-empty"><p>正在算同图…</p></div>';
    return;
  }
  if (state.dupError) {
    root.innerHTML = `<div class="il-empty"><p>同图没读出来：${esc(state.dupError)}</p></div>`;
    return;
  }
  if (!state.dupGroups.length) {
    root.innerHTML = `<div class="il-empty"><p>还没有同图。采集入库时会算 pHash，撞上的会在这里并排；现在一组都没有。</p>
      <button class="ig-btn primary small" data-go-collect type="button">去采集一批</button></div>`;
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
}

async function loadDupes() {
  state.dupLoading = true;
  state.dupError = "";
  renderDuplicates();
  try {
    const data = await api(`${API}/reference_duplicates`);
    state.dupGroups = data.groups || [];
    state.dupLoaded = true;
  } catch (err) {
    state.dupGroups = [];
    state.dupError = err.message || String(err);
  } finally {
    state.dupLoading = false;
    renderDuplicates();
  }
}

/* ---------------------------------------------------------------- 采集集 */

function renderHighlights() {
  const allCount = state.collections.reduce((sum, c) => sum + (c.item_count || 0), 0);
  const all = `
    <button class="ig-hl ${state.collectionId === "" ? "active" : ""}" data-cid="" type="button">
      <span class="ring"><span><span class="num">${fmt(allCount)}</span></span></span>
      <span class="label">全部样本</span>
      <span class="sub">${state.collections.length} 批</span>
    </button>`;

  const cards = state.collections.map((c) => {
    const cover = state.covers.get(Number(c.id));
    const active = String(state.collectionId) === String(c.id);
    const progress = c.progress || {};
    const running = progress.status === "running";
    const inner = cover
      ? `<img src="${esc(cover)}" alt="" loading="lazy" />`
      : `<span class="num">${fmt(c.item_count || 0)}</span>`;
    const sub = running
      ? `${progress.done || 0}/${progress.total || 0} 采集中`
      : `${fmt(c.item_count || 0)} 条`;
    return `
      <button class="ig-hl ${active ? "active" : ""} ${running ? "is-running" : ""}" data-cid="${esc(c.id)}" type="button" title="${esc(c.name)}">
        <span class="ring"><span>${inner}</span></span>
        <span class="label">${esc(c.name)}</span>
        <span class="sub">${sub}</span>
      </button>`;
  }).join("");

  $("#highlights").innerHTML = all + cards;

  const firstCover = state.collections.length ? state.covers.get(Number(state.collections[0].id)) : null;
  if (firstCover) $("#profile-avatar").innerHTML = `<img src="${esc(firstCover)}" alt="" />`;
}

function renderCollectionList() {
  const box = $("#collection-list");
  if (!box) return;
  $("#collections-empty").hidden = state.collections.length > 0;
  if (!state.collections.length) { box.innerHTML = ""; return; }
  box.innerHTML = state.collections.map((c) => {
    const p = c.progress || {};
    const percent = p.total ? Math.round((p.done / p.total) * 100) : 0;
    const cover = state.covers.get(Number(c.id));
    const source = String(c.source || "");
    const sourceText = source.startsWith("hf_") ? "公开数据集导入" : source;
    const statusText = { done: "抓完了", failed: "没抓成", running: "正在抓", pending: "排队中" }[c.status] || c.status || "";
    return `
      <div class="ig-collection-row" data-cid="${esc(c.id)}">
        <div class="cover">${cover ? `<img src="${esc(cover)}" alt="" />` : ""}</div>
        <div>
          <div class="title">${esc(c.name)} ${c.is_test ? '<span class="ins-badge">测试</span>' : ""}</div>
          <div class="meta">${fmt(c.item_count || 0)} 条 · ${fmt(c.with_image_count || 0)} 张图 · ${esc(statusText)}${p.status === "running" ? ` · ${p.done}/${p.total}` : ""}${sourceText ? " · " + esc(sourceText) : ""}</div>
          ${p.status === "running" ? `<div class="bar"><i style="width:${percent}%"></i></div>` : ""}
        </div>
        <button class="go" data-open="${esc(c.id)}" type="button">查看</button>
      </div>`;
  }).join("");
}

async function ensureCovers() {
  const missing = state.collections
    .filter((c) => !state.covers.has(Number(c.id)) && (c.item_count || 0) > 0)
    .slice(0, 8);
  if (!missing.length) return;
  await Promise.all(missing.map(async (c) => {
    try {
      const data = await api(`${API}/reference_items?collection_id=${c.id}&limit=1&sort=heat`);
      const first = (data.items || [])[0];
      state.covers.set(Number(c.id), first && first.file_url ? first.file_url : null);
    } catch (_) { state.covers.set(Number(c.id), null); }
  }));
  renderHighlights();
  renderCollectionList();
}

async function loadCollections() {
  const data = await api(`${API}/reference_collections`);
  state.collections = data.collections || [];
  renderHighlights();
  renderCollectionList();
  syncCollectionFilter();
  ensureCovers();
}

function syncCollectionFilter() {
  const select = $("#f-collection");
  if (!select) return;
  const current = String(state.collectionId || "");
  select.innerHTML = `<option value="">全部批次</option>` + state.collections.map((c) =>
    `<option value="${esc(c.id)}">${esc(c.name)}（${fmt(c.item_count || 0)}）</option>`).join("");
  select.value = current;
}

/* ---------------------------------------------------------------- 样本 */

function gridTile(item) {
  const img = item.file_url
    ? `<img src="${esc(item.file_url)}" alt="" loading="lazy" />`
    : `<span class="noimg">未落本地图</span>`;
  const m = item.metrics || {};
  return `<button class="ins-tile" data-id="${esc(item.id)}" type="button">
    ${img}
    <span class="ov"><span>${ICONS.heart}${fmt(m.likes)}</span><span>${ICONS.comment}${fmt(m.comments)}</span></span>
  </button>`;
}

function feedTile(item) {
  const m = item.metrics || {};
  const handle = item.account_handle || "unknown";
  const img = item.file_url
    ? `<img src="${esc(item.file_url)}" alt="" loading="lazy" />`
    : `<span class="noimg">未落本地图</span>`;
  const type = item.media_type === "carousel" ? ICONS.carousel : item.media_type === "reel" ? ICONS.reel : "";
  return `<article class="ins-tile" data-id="${esc(item.id)}">
    <div class="tile-head">
      <div class="ava">${initial(handle)}</div>
      <div class="who"><b>@${esc(handle)}</b><span>${esc(typeLabel(item))} · ${esc(item.aspect_label || "")}</span></div>
      <span class="tile-type">${type}</span>
    </div>
    <div class="tile-media">${img}</div>
    <div class="tile-acts">${ICONS.heart}${ICONS.comment}${ICONS.share}<span class="spacer"></span>${ICONS.bookmark}</div>
    <div class="tile-likes">${fmt(m.likes)} 次赞</div>
    <div class="tile-cap"><b>@${esc(handle)}</b> ${esc(item.caption || "（无文案）")}</div>
    <div class="tile-time">${day(item.posted_at)} · 评论 ${fmt(m.comments)} · 热度 ${fmt(m.heat)}</div>
  </article>`;
}

function listTile(item) {
  const img = item.file_url
    ? `<img src="${esc(item.file_url)}" alt="" loading="lazy" />`
    : `<span class="noimg">未落本地图</span>`;
  const m = item.metrics || {};
  return `<button class="ins-tile" data-id="${esc(item.id)}" type="button">
    ${img}
    <span class="row-main">
      <span class="row-title">${esc(item.caption || item.post_id || "无文案")}</span>
      <span class="row-sub">@${esc(item.account_handle || "unknown")} · ${day(item.posted_at)} · ${esc(typeLabel(item))}</span>
      <span class="row-metrics">赞 <b>${fmt(m.likes)}</b> · 评 <b>${fmt(m.comments)}</b> · 热度 <b>${fmt(m.heat)}</b></span>
    </span>
  </button>`;
}

function tileFor(item) {
  if (state.view === "feed") return feedTile(item);
  if (state.view === "list") return listTile(item);
  return gridTile(item);
}

function renderItems(reset) {
  const grid = $("#items");
  grid.classList.toggle("is-feed", state.view === "feed");
  grid.classList.toggle("is-list", state.view === "list");
  if (reset) {
    grid.innerHTML = "";
    if (!state.items.length) {
      grid.innerHTML = `<div class="ig-empty-note" style="grid-column:1/-1">
        <p>这里还没有样本。去「采集」按一个话题标签或账号清单开第一批，或者把筛选放宽（批次、类型、尺寸、搜索词）。</p>
        <button class="ig-btn primary small" data-go-collect type="button">去采集一批</button>
      </div>`;
      $("#btn-more").hidden = true;
      $("#items-meta").textContent = "0 条";
      return;
    }
  }
  const html = state.items.map(tileFor).join("");
  if (reset) grid.innerHTML = html;
  else grid.insertAdjacentHTML("beforeend", html);
  $("#items-meta").textContent = `${state.items.length} / ${fmt(state.total)} 条`;
  $("#btn-more").hidden = state.items.length >= state.total;
}

async function loadItems(reset = true) {
  if (reset) { state.offset = 0; state.items = []; }
  const params = new URLSearchParams({
    limit: String(state.limit),
    offset: String(state.offset),
    sort: $("#f-sort").value,
  });
  if (state.collectionId) params.set("collection_id", state.collectionId);
  if ($("#f-media").value) params.set("media_type", $("#f-media").value);
  if ($("#f-aspect").value) params.set("aspect", $("#f-aspect").value);
  const q = $("#f-q").value.trim();
  if (q) params.set("q", q);

  const data = await api(`${API}/reference_items?${params.toString()}`);
  state.total = data.total || 0;
  state.items = reset ? (data.items || []) : state.items.concat(data.items || []);
  state.offset = state.items.length;
  renderItems(reset);
}

/* ---------------------------------------------------------------- 采集任务 */

function showTask(text, sub, percent, tone) {
  const box = $("#task-box");
  box.hidden = false;
  box.innerHTML = `
    <div class="ins-task ${tone || ""}">
      <div class="ins-task-head"><b>${esc(text)}</b><span>${esc(sub || "")}</span></div>
      <div class="ins-task-bar"><i style="width:${Math.max(0, Math.min(100, percent))}%"></i></div>
    </div>`;
}

async function startCollect() {
  const btn = $("#btn-collect");
  const targets = $("#targets").value.trim();
  if (!targets) { $("#targets").focus(); return; }
  btn.disabled = true;
  $("#page-error").hidden = true;
  try {
    const data = await api(`${API}/ig_collect`, {
      method: "POST",
      body: JSON.stringify({
        mode: state.mode,
        targets,
        limit: Number($("#limit").value) || 50,
        min_likes: Number($("#min-likes").value) || 0,
        collection_name: $("#collection-name").value.trim() || undefined,
      }),
    });
    state.taskId = data.task_id;
    state.taskTicks = 0;
    state.taskStart = Date.now();
    if (data.sync && data.result) { applyTaskResult(data.result); return; }
    showTask("采集已入队", "等待 worker 接手…", 6, "");
    pollTask();
  } catch (err) {
    $("#page-error").hidden = false;
    $("#page-error").innerHTML = `<b>${esc(err.code || "E_UNKNOWN")}</b> · ${esc(err.message)}<br>${esc(err.hint || "")}`;
    setPane("collect");
  } finally {
    btn.disabled = false;
    loadCollections();
  }
}

async function pollTask() {
  if (state.taskTimer) clearTimeout(state.taskTimer);
  if (!state.taskId) return;
  try {
    const task = await api(`${API}/ig_task?id=${state.taskId}`);
    state.taskTicks += 1;
    if (task.status === "pending" || task.status === "running") {
      if (!state.taskStart) state.taskStart = Date.now();
      const secs = Math.max(1, Math.round((Date.now() - state.taskStart) / 1000));
      showTask("采集中", `任务 #${task.id} · ${secs}s · 限速生效中`, 6 + (state.taskTicks % 6) * 6, "");
      if (state.taskTicks % 3 === 0) loadCollections();
      state.taskTimer = setTimeout(pollTask, 1600);
      return;
    }
    if (task.status === "done") { applyTaskResult(task.result || {}); return; }
    if (task.status === "failed") {
      showTask("采集失败", task.error || "没有拿到原因", 100, "bad");
      $("#page-error").hidden = false;
      $("#page-error").innerHTML = `<b>采集失败</b><br>${esc(task.error || "未知错误")}<br>按提示处理后重试；不要反复重建会话。`;
      state.taskStart = 0;
      loadCollections(); loadStats();
      return;
    }
    showTask(`任务状态：${task.status}`, "刷新一次看看", 100, "warn");
  } catch (err) {
    showTask("任务状态读取失败", err.message, 100, "bad");
    state.taskTimer = setTimeout(pollTask, 3000);
  }
}

function applyTaskResult(result) {
  state.taskStart = 0;
  if (state.taskTimer) { clearTimeout(state.taskTimer); state.taskTimer = null; }
  const fetched = result.fetched || 0;
  showTask(
    fetched ? "采集完成" : "没采到样本",
    `扫描 ${fmt(result.scanned)} 条 · 命中 ${fmt(fetched)} 条 · 入库 ${fmt(result.imported)} 条${result.failed ? ` · 失败 ${result.failed}` : ""} · ${result.elapsed_sec || "—"}s`,
    100,
    fetched ? "" : "bad",
  );
  const errs = (result.errors || []).filter((e) => e.code);
  if (errs.length) {
    $("#task-box").insertAdjacentHTML("beforeend",
      `<div class="ins-task-err">${errs.map((e) => `<div><b>${esc(e.code)}</b> ${esc(e.message)} <span>${esc(e.hint || "")}</span></div>`).join("")}</div>`);
  }
  loadCollections(); loadStats(); loadItems(true);
  if (fetched) setPane("samples");
}

/* ---------------------------------------------------------------- 帖子分离视图 */

function rightsBadge(item) {
  const rights = item.rights_status || "unknown";
  const cls = rights === "owned" || rights === "licensed" ? "own" : rights === "unknown" ? "unk" : "ref";
  return `<span class="ins-badge ${cls}">${esc(item.rights_label || "未知")}</span>`;
}

async function openPost(id) {
  const item = await api(`${API}/reference_item?id=${id}`);
  state.detail = item;
  $("#post-media").innerHTML = item.file_url
    ? `<img src="${esc(item.file_url)}" alt="" />`
    : `<div class="noimg">这条样本没有落到本地原图</div>`;

  const metrics = item.metrics || {};
  const snapshots = item.snapshots || [];
  const snapRows = snapshots.length ? snapshots.map((s) => `
      <tr><td>${esc(String(s.captured_at || "").slice(0, 16).replace("T", " "))}</td>
        <td class="num">${fmt(s.like_count)}</td><td class="num">${fmt(s.comment_count)}</td></tr>`).join("")
    : `<tr><td colspan="3" style="color:var(--ig-muted)">没有历史快照（首次采集只有当前值）</td></tr>`;

  $("#post-side").innerHTML = `
    <div class="ins-post-head">
      <div class="ins-avatar">${initial(item.account_handle)}</div>
      <div class="who"><b>@${esc(item.account_handle || "unknown")}</b>
        <span>${item.account_followers ? `${fmt(item.account_followers)} 粉丝 · ` : ""}${esc(typeLabel(item))} · ${esc(item.aspect_label || "")}</span></div>
      <span class="spacer"></span>
      ${rightsBadge(item)}
      <button class="ig-btn small" data-close="1" type="button">关闭</button>
    </div>
    <div class="ins-post-body">
      <p class="ins-caption">${esc(item.caption || "（无文案）")}</p>
      <div class="ins-metrics">
        <span class="m">${ICONS.heart}<b>${fmt(metrics.likes)}</b></span>
        <span class="m">${ICONS.comment}<b>${fmt(metrics.comments)}</b></span>
        <span class="m"><b>${fmt(metrics.heat)}</b> 热度</span>
      </div>
      <div class="ins-post-date">发布于 ${day(item.posted_at)} · 收藏和分享数 Instagram 不公开</div>
      <div class="ins-sec-title">基本信息</div>
      <div class="ins-kv">
        <span class="k">帖子编号</span><span class="v">${esc(item.post_id || "")}</span>
        <span class="k">原帖</span><span class="v"><a href="${esc(item.post_url || "#")}" target="_blank" rel="noopener">${esc(item.post_url || "—")}</a></span>
        <span class="k">批次</span><span class="v">#${esc(item.collection_id || "—")}</span>
        <span class="k">标签</span><span class="v">${item.hashtags && item.hashtags.length ? item.hashtags.map((h) => `#${esc(h)}`).join(" ") : "—"}</span>
        <span class="k">尺寸</span><span class="v">${item.width || "—"} × ${item.height || "—"}</span>
      </div>
      <div class="ins-sec-title">指标快照</div>
      <table class="ins-table">
        <thead><tr><th>采集时间</th><th style="text-align:right">赞</th><th style="text-align:right">评</th></tr></thead>
        <tbody>${snapRows}</tbody>
      </table>
      <div class="ins-sec-title">版权判定</div>
      <div class="ins-rights">
        <label class="ins-field"><span>授权状态</span>
          <select id="d-rights">${["unknown", "reference_only", "licensed", "owned"].map((r) => {
            const label = { unknown: "未知", reference_only: "仅参考", licensed: "已授权", owned: "自有" }[r];
            return `<option value="${r}" ${item.rights_status === r ? "selected" : ""}>${label}</option>`;
          }).join("")}</select>
        </label>
        <label class="ins-field"><span>处理状态</span>
          <select id="d-status">${["new", "reviewed", "selected", "discarded", "converted"].map((s) => {
            const label = { new: "新入库", reviewed: "已复核", selected: "已选中", discarded: "已弃用", converted: "已转图组" }[s];
            return `<option value="${s}" ${item.status === s ? "selected" : ""}>${label}</option>`;
          }).join("")}</select>
        </label>
        <label class="ins-field"><span>备注（授权已有时写来源和时间）</span>
          <input id="d-note" placeholder="比如：品牌方授权 2026-11" value="${esc(item.rights_note || "")}" />
        </label>
        <button class="ig-btn primary small" id="btn-save-decision" type="button">保存</button>
      </div>
    </div>
    <div class="ins-post-foot">
      <a class="ig-btn small" href="${esc(item.post_url || "#")}" target="_blank" rel="noopener">打开原帖</a>
      <button class="ig-btn small" id="btn-to-studio" type="button">转图组</button>
      <button class="ig-btn small" data-close="1" type="button">返回</button>
    </div>`;

  history.replaceState(null, "", `#post=${item.id}`);
  $("#post-modal").classList.add("open");
  $("#post-modal").setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  $("#btn-save-decision").addEventListener("click", saveDecision);
  $("#btn-to-studio").addEventListener("click", toStudio);
}

let loginPending = null;

function syncOverflow() {
  const anyOpen = $("#post-modal").classList.contains("open")
    || $("#guide-modal").classList.contains("open")
    || $("#login-modal").classList.contains("open");
  document.body.style.overflow = anyOpen ? "hidden" : "";
}

function toast(text) {
  const el = $("#toast");
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { el.hidden = true; }, 3200);
}

function showLoginMsg(text, tone) {
  const el = $("#login-msg");
  el.hidden = false;
  el.className = `ins-login-msg ${tone || "warn"}`;
  el.textContent = text;
}

function openLogin() {
  if ($("#guide-modal").classList.contains("open")) closeGuide();
  $("#login-modal").classList.add("open");
  $("#login-modal").setAttribute("aria-hidden", "false");
  $("#login-msg").hidden = true;
  syncOverflow();
  setTimeout(() => (loginPending ? $("#login-code") : $("#login-user")).focus(), 80);
}

function closeLogin() {
  $("#login-modal").classList.remove("open");
  $("#login-modal").setAttribute("aria-hidden", "true");
  $("#login-pass").value = "";
  $("#login-code").value = "";
  $("#login-code-box").hidden = true;
  $("#login-msg").hidden = true;
  $("#login-user").disabled = false;
  $("#login-pass").disabled = false;
  loginPending = null;
  $("#btn-login").textContent = "登录并保存";
  $("#btn-login").disabled = false;
  syncOverflow();
}

async function submitLogin(event) {
  event.preventDefault();
  const btn = $("#btn-login");
  const user = $("#login-user").value.trim();
  const pass = $("#login-pass").value;
  const code = $("#login-code").value.trim();
  if (!loginPending && (!user || !pass)) {
    showLoginMsg("用户名和密码都要填。", "warn");
    return;
  }
  if (loginPending && !code) {
    showLoginMsg("把手机上的验证码填一下。", "warn");
    $("#login-code").focus();
    return;
  }
  btn.disabled = true;
  btn.textContent = loginPending ? "验证中…" : "登录中…";
  try {
    const payload = loginPending
      ? { pending_id: loginPending, code }
      : { username: user, password: pass };
    const data = await api(`${API}/ig_login`, { method: "POST", body: JSON.stringify(payload) });
    if (data.need_code) {
      loginPending = data.pending_id;
      $("#login-code-box").hidden = false;
      $("#login-user").disabled = true;
      $("#login-pass").disabled = true;
      $("#login-code").focus();
      showLoginMsg("Instagram 要两步验证码：看一下手机，输 6 位码再点一次。", "warn");
      return;
    }
    closeLogin();
    await loadStatus();
    toast(`已连上 @${data.username || user}，可以开抓了。`);
  } catch (err) {
    const detail = err.hint ? `${err.message} ${err.hint}` : err.message;
    showLoginMsg(detail, "bad");
  } finally {
    btn.disabled = false;
    btn.textContent = loginPending ? "验证并保存" : "登录并保存";
  }
}

function openGuideAt(keyword) {
  openGuide();
  if (!keyword) return;
  const head = Array.from(document.querySelectorAll("#guide-modal h3"))
    .find((h) => h.textContent.includes(keyword));
  if (head) head.scrollIntoView({ block: "start" });
}

function initOnboard() {
  try {
    if (localStorage.getItem("ins_onboard") === "off") { $("#onboard").hidden = true; return; }
  } catch (_) { /* 隐私模式下 localStorage 可能不可用 */ }
  $("#onboard").hidden = false;
}

function openGuide() {
  $("#guide-modal").classList.add("open");
  $("#guide-modal").setAttribute("aria-hidden", "false");
  $("#guide-modal .ins-guide-body").scrollTop = 0;
  document.body.style.overflow = "hidden";
}

function closeGuide() {
  $("#guide-modal").classList.remove("open");
  $("#guide-modal").setAttribute("aria-hidden", "true");
  syncOverflow();
}

function closePost() {
  history.replaceState(null, "", location.pathname);
  $("#post-modal").classList.remove("open");
  $("#post-modal").setAttribute("aria-hidden", "true");
  syncOverflow();
}

async function saveDecision() {
  if (!state.detail) return;
  const btn = $("#btn-save-decision");
  btn.disabled = true;
  try {
    await api(`${API}/reference_decision`, {
      method: "POST",
      body: JSON.stringify({
        item_id: state.detail.id,
        rights_status: $("#d-rights").value,
        rights_note: $("#d-note").value.trim(),
        status: $("#d-status").value,
      }),
    });
    closePost();
    await loadItems(true);
    loadStats();
  } catch (err) {
    alert(`${err.code || "错误"}：${err.message}\n${err.hint || ""}`);
  } finally { btn.disabled = false; }
}

async function toStudio() {
  if (!state.detail) return;
  try {
    const data = await api(`${API}/reference_to_studio`, {
      method: "POST", body: JSON.stringify({ item_id: state.detail.id }),
    });
    closePost();
    window.open(data.studio_url, "_blank", "noopener");
  } catch (err) {
    alert(`${err.code || "错误"}：${err.message}\n${err.hint || ""}`);
  }
}

/* ---------------------------------------------------------------- 绑定 */

function bind() {
  $("#ig-tabs").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-pane]");
    if (btn) setPane(btn.dataset.pane);
  });

  $("#mode-tabs").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-mode]");
    if (!btn) return;
    state.mode = btn.dataset.mode;
    $$("#mode-tabs button").forEach((b) => b.classList.toggle("on", b === btn));
    const isTag = state.mode === "hashtag";
    $("#targets").placeholder = isTag ? "#homedecor\n#homeorganization" : "brand_a\nbrand_b";
    $("#mode-sub").textContent = isTag
      ? "想看这个品类大家都在怎么拍？填几个标签就行。"
      : "想盯几个做得好的号？填它们的账号名，抓最近的帖子。";
    $("#targets-label").textContent = isTag ? "填标签" : "填账号";
    $("#targets-help").textContent = isTag ? "一行一个，最多 5 个，记得带 #" : "一行一个，最多 5 个，带不带 @ 都认";
  });

  $("#gallery-tabs").addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-view]");
    if (!btn) return;
    state.view = btn.dataset.view;
    $$("#gallery-tabs button").forEach((b) => b.classList.toggle("on", b === btn));
    renderItems(true);
  });

  $("#highlights").addEventListener("click", (event) => {
    const btn = event.target.closest(".ig-hl");
    if (!btn) return;
    state.collectionId = btn.dataset.cid || "";
    $("#f-collection").value = state.collectionId;
    renderHighlights();
    setPane("samples");
    loadItems(true);
  });

  $("#collection-list").addEventListener("click", (event) => {
    const target = event.target.closest("[data-open], [data-cid]");
    if (!target) return;
    const cid = target.dataset.open || target.dataset.cid || "";
    if (!cid) return;
    state.collectionId = cid;
    $("#f-collection").value = cid;
    renderHighlights();
    setPane("samples");
    loadItems(true);
  });

  $("#items").addEventListener("click", (event) => {
    if (event.target.closest("[data-go-collect]")) { setPane("collect"); return; }
    const tile = event.target.closest(".ins-tile");
    if (!tile) return;
    openPost(tile.dataset.id).catch((err) => alert(err.message));
  });

  $("#duplicates").addEventListener("click", (event) => {
    if (event.target.closest("[data-go-collect]")) { setPane("collect"); return; }
    const cell = event.target.closest("[data-dup-id]");
    if (!cell) return;
    openPost(cell.dataset.dupId).catch((err) => alert(err.message));
  });

  $("#btn-empty-collect").addEventListener("click", () => setPane("collect"));

  $$(".ig-flow-step").forEach((step) => {
    step.addEventListener("click", () => {
      const n = step.dataset.step;
      if (n === "1") {
        setPane("collect");
        const note = $("#session-note");
        if (!note.hidden) note.scrollIntoView({ block: "center", behavior: "smooth" });
      } else if (n === "2") {
        setPane("collect");
        $("#targets").focus();
      } else {
        setPane("samples");
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    });
  });

  initOnboard();
  $("#btn-onboard-guide").addEventListener("click", () => openGuideAt("第一次用"));
  $("#login-form").addEventListener("submit", submitLogin);
  $("#btn-login-close").addEventListener("click", closeLogin);
  $("#login-modal").addEventListener("click", (event) => {
    if (event.target.dataset.closeLogin || event.target.id === "login-modal") closeLogin();
  });
  const guideLogin = $("#btn-guide-login");
  if (guideLogin) guideLogin.addEventListener("click", openLogin);
  $("#btn-onboard-close").addEventListener("click", () => {
    $("#onboard").hidden = true;
    try { localStorage.setItem("ins_onboard", "off"); } catch (_) { /* 忽略 */ }
  });
  $("#btn-rights-guide").addEventListener("click", () => openGuideAt("版权"));

  const gbtn = $("#btn-guide");
  if (gbtn) gbtn.addEventListener("click", openGuide);
  $("#btn-guide-top").addEventListener("click", openGuide);
  $("#btn-guide-close").addEventListener("click", closeGuide);
  $("#guide-modal").addEventListener("click", (event) => {
    if (event.target.dataset.closeGuide || event.target.id === "guide-modal") closeGuide();
  });

  $("#btn-collect").addEventListener("click", startCollect);
  $("#btn-open-collect").addEventListener("click", () => setPane("collect"));
  $("#btn-session-help").addEventListener("click", openLogin);
  $("#session-chip").addEventListener("click", () => {
    if ($("#session-chip").dataset.tone === "ok") return;
    openLogin();
  });

  ["#f-collection", "#f-media", "#f-aspect", "#f-sort"].forEach((sel) => {
    $(sel).addEventListener("change", () => loadItems(true).catch((err) => alert(err.message)));
  });
  $("#f-q").addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    setPane("samples");
    loadItems(true).catch((err) => alert(err.message));
  });
  $("#btn-more").addEventListener("click", () => loadItems(false).catch((err) => alert(err.message)));
  $("#btn-refresh").addEventListener("click", () => { loadStatus(); loadCollections(); loadStats(); loadItems(true); if (state.dupLoaded) loadDupes(); });

  $("#post-modal").addEventListener("click", (event) => {
    if (event.target.dataset.close || event.target.id === "post-modal") closePost();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if ($("#login-modal").classList.contains("open")) { closeLogin(); return; }
    if ($("#guide-modal").classList.contains("open")) { closeGuide(); return; }
    closePost();
  });
}

function boot() {
  bind();
  loadStatus();
  loadStats();
  loadCollections().catch((err) => {
    $("#page-error").hidden = false;
    $("#page-error").innerHTML = `<b>${esc(err.code || "错误")}</b> · ${esc(err.message)}`;
  });
  loadItems(true).catch((err) => {
    $("#page-error").hidden = false;
    $("#page-error").innerHTML = `<b>${esc(err.code || "错误")}</b> · ${esc(err.message)}`;
  });
  const paneHash = (location.hash.match(/^#(samples|duplicates|collections|collect)$/) || [])[1];
  setPane(paneHash || "samples");
  const deep = (location.hash.match(/post=(\d+)/) || []).pop();
  if (deep) openPost(deep).catch(() => {});
}

boot();
