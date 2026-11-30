import '/nav.js';
import { api, toast, fmtTime, escapeHtml } from '/app.js';

const $ = (id) => document.getElementById(id);
const DEFAULT_FILTERS = {
  category: '',
  cover: 'all',
  product: 'all',
  dedupe: 'all',
  min_plays: '',
  min_likes: '',
  snapshot_id: null,
  sort: 'plays',
  order: 'desc',
};

const state = {
  tab: 'items',
  view: localStorage.getItem('tt_collect_view') === 'table' ? 'table' : 'cards',
  page: 1,
  size: 30,
  q: '',
  filters: { ...DEFAULT_FILTERS },
  status: null,
  facets: null,
  items: [],
  meta: null,
  groups: [],
  files: [],
  snapshots: [],
  snapshotDir: '',
  loading: false,
  error: '',
  seq: 0,
  drawerId: null,
  busy: false,
  libLoaded: false,
  libLoading: false,
  libError: '',
  libItems: [],
  libTotal: 0,
  libQ: '',
  libSeq: 0,
  libViewList: [],
  libViewId: null,
  pendingLibId: null,
  itemsQ: '',
};

let lastModalFocus = null;
let lastDrawerFocus = null;
let confirmResolve = null;

const IS = {
  play: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7Z"/></svg>',
  heart: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.8 8.6c0 5.4-8.8 10.4-8.8 10.4S3.2 14 3.2 8.6A4.6 4.6 0 0 1 12 6.3a4.6 4.6 0 0 1 8.8 2.3Z"/></svg>',
  comment: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a8 8 0 0 1-8 8H7l-4 2v-5a8 8 0 0 1-3-6 8 8 0 0 1 8-8h6a8 8 0 0 1 7 9Z"/></svg>',
  image: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="m4 17 4-4 3 3 3-3 6 6"/></svg>',
  file: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v5h5"/></svg>',
  alert: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 2 20h20L12 3Z"/><path d="M12 9v5M12 17h.01"/></svg>',
  close: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 5 14 14M19 5 5 19"/></svg>',
  upload: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5"/><path d="M5 16v4h14v-4"/></svg>',
  external: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9"/><path d="M18 13v6H5V6h6"/></svg>',
  copy: '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="11" height="11"/><path d="M5 15V5h10"/></svg>',
};

function esc(value) { return escapeHtml(value); }
function num(value) {
  if (value === null || value === undefined || value === '') return '待补';
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString('en-US') : String(value);
}
function compact(value) {
  if (value === null || value === undefined || value === '') return '';
  const n = Number(value);
  if (!Number.isFinite(n)) return '';
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
  return String(n);
}
function pct(value) {
  if (value === null || value === undefined || value === '') return '待补';
  const n = Number(value);
  if (!Number.isFinite(n)) return '待补';
  return `${(n * 100).toFixed(2)}%`;
}
function duration(value) {
  if (value === null || value === undefined || value === '') return '';
  const n = Number(value);
  if (!Number.isFinite(n)) return '';
  if (n < 60) return `${Math.round(n)}s`;
  return `${Math.floor(n / 60)}:${String(Math.round(n % 60)).padStart(2, '0')}`;
}
function shortDate(value) {
  if (!value) return '待补';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}
function timeText(value) { return value ? fmtTime(value) : '待补'; }
function safeUrl(value) {
  if (!value) return '';
  try {
    const u = new URL(String(value));
    return ['http:', 'https:'].includes(u.protocol) ? u.href : '';
  } catch (err) {
    return '';
  }
}
function errText(err) {
  return (err && (err.message || err.code)) ? String(err.message || err.code) : '请求失败';
}
function authorOf(it) {
  if (it.author_handle) return `@${it.author_handle}`;
  return it.author_name || '待补';
}
function coverApi(it) { return `/api/v1/m6/video_cover?id=${encodeURIComponent(it.id)}&v=${encodeURIComponent(it.cover_version || 0)}`; }
function coverSourceOf(it) {
  if (!it.cover_exists) return 'missing';
  return it.cover_source === 'first_frame' ? 'first_frame' : 'tiktok_cover';
}
function coverSourceLabel(it) {
  const source = coverSourceOf(it);
  return source === 'first_frame' ? '临时首帧' : (source === 'missing' ? '缺封面' : 'TikTok封面');
}

function isDefaultFilters() {
  return !state.filters.category
    && state.filters.cover === 'all'
    && state.filters.product === 'all'
    && state.filters.dedupe === 'all'
    && !state.filters.min_plays
    && !state.filters.min_likes
    && !state.filters.snapshot_id;
}

function activeFilterCount() {
  let n = 0;
  if (state.filters.category) n += 1;
  if (state.filters.cover !== 'all') n += 1;
  if (state.filters.product !== 'all') n += 1;
  if (state.filters.dedupe !== 'all') n += 1;
  if (state.filters.min_plays) n += 1;
  if (state.filters.min_likes) n += 1;
  if (state.filters.snapshot_id) n += 1;
  return n;
}

function syncFilterCount() {
  const el = $('filter-count');
  if (!el) return;
  const n = activeFilterCount();
  el.textContent = String(n);
  el.hidden = n === 0;
}

function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll('.tt-tab').forEach((btn) => {
    const on = btn.dataset.tab === tab;
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  $('view-items').hidden = tab !== 'items';
  $('view-library').hidden = tab !== 'library';
  $('view-groups').hidden = tab !== 'groups';
  $('view-snapshots').hidden = tab !== 'snapshots';
  document.body.classList.toggle('is-library-tab', tab === 'library');
  $('chips-wrap').hidden = tab === 'library';
  $('btn-filter').hidden = tab === 'library';
  $('items-meta').hidden = tab === 'library';
  if (tab === 'snapshots') $('notice').hidden = true;
  else if (tab === 'library') $('notice').hidden = true;
  else if (state.status) renderStatus();
  if (tab === 'library' && (!state.libLoaded || state.libQ !== state.q)) loadLibrary();
  if (tab === 'items' && state.itemsQ !== state.q) loadItems();
  if (tab === 'groups' && !state.groups.length) loadGroups();
  if (tab === 'snapshots' && !state.files.length) loadSnapshots();
}

function updateTabCounts() {
  if (state.status) $('tab-count-items').textContent = String(state.status.items ?? 0);
  if (state.status) $('tab-count-library').textContent = String(state.status.cover_ok ?? 0);
  if (state.groups) $('tab-count-groups').textContent = String(state.groups.length ?? 0);
  if (state.files) $('tab-count-snapshots').textContent = String(state.files.length ?? 0);
}

function renderStatus() {
  const s = state.status || {};
  const has = Number(s.items || 0) > 0;
  const cover = has && s.cover_rate !== null && s.cover_rate !== undefined && Number.isFinite(Number(s.cover_rate))
    ? `${Math.round(Number(s.cover_rate) * 100)}%` : '—';
  const missing = has ? num(s.missing_cover) : '0';
  $('statline').innerHTML = `
    <div class="tt-stat link" data-stat="all"><div class="v">${has ? num(s.items) : '0'}</div><div class="k">采集条目</div></div>
    <div class="tt-stat link" data-stat="kept"><div class="v">${has ? num(s.kept) : '0'}</div><div class="k">保留</div></div>
    <div class="tt-stat link ${Number(s.cover_rate) >= .8 ? 'ok' : ''}" data-stat="cover"><div class="v">${cover}</div><div class="k">封面覆盖 · ${has ? `${num(s.cover_ok)}/${num(s.items)}` : '暂无条目'}</div></div>
    <div class="tt-stat link warn" data-stat="missing"><div class="v">${missing}</div><div class="k">缺封面</div></div>
    <div class="tt-stat link" data-stat="snapshots"><div class="v">${has ? num(s.snapshots) : '0'}</div><div class="k">批次</div></div>`;

  const failed = Array.isArray(s.failed_snapshots) ? s.failed_snapshots : [];
  const notice = $('notice');
  if (failed.length) {
    const first = failed[0];
    notice.hidden = false;
    notice.className = 'tt-notice';
    const why = String(first.error_code || '').includes('NO_ADAPTER') ? '单链接未接适配器' : String(first.error_message || first.error_code || '原因未记录');
    notice.innerHTML = `${IS.alert}<div><strong>${failed.length} 个采集失败</strong>：${esc(why.length > 30 ? why.slice(0, 30) + '…' : why)} <span class="tt-notice-sub">指标留空，不补 0。</span></div><button type="button" data-goto="snapshots">查看收件箱</button>`;
  } else {
    notice.hidden = true;
    notice.innerHTML = '';
  }
  updateTabCounts();
}

function updateChipsFade() {
  const wrap = $('chips-wrap');
  const box = $('chips');
  if (!wrap || !box) return;
  wrap.classList.toggle('is-scrollable', box.scrollWidth - box.clientWidth > 4);
}

function renderChips() {
  const counts = state.facets?.counts || {};
  const cats = state.facets?.categories || [];
  const f = state.filters;
  const allActive = isDefaultFilters() && !state.q;
  const chips = [];
  chips.push(`<button class="tt-chip ${allActive ? 'on' : ''}" type="button" data-chip="reset">全部 <span class="num">${num(counts.all ?? state.status?.items ?? '')}</span></button>`);
  if (f.snapshot_id) {
    const snap = (state.facets?.snapshots || []).find((x) => String(x.id) === String(f.snapshot_id));
    const label = snap ? String(snap.snapshot_ref || `批次 #${snap.id}`).replace(/_raw\.json$|\.json$/i, '') : `批次 #${f.snapshot_id}`;
    chips.push(`<button class="tt-chip on" type="button" data-chip="snapshot:${f.snapshot_id}">${esc(label)} ×</button>`);
  }
  chips.push(`<button class="tt-chip ${f.dedupe === 'kept' ? 'on' : ''}" type="button" data-chip="dedupe:kept">保留 <span class="num">${num(counts.kept ?? '')}</span></button>`);
  chips.push(`<button class="tt-chip ${f.dedupe === 'capped' ? 'on' : ''}" type="button" data-chip="dedupe:capped">配额剔除 <span class="num">${num(counts.capped ?? '')}</span></button>`);
  chips.push(`<button class="tt-chip ${f.dedupe === 'dup' ? 'on' : ''}" type="button" data-chip="dedupe:dup">重复 <span class="num">${num(counts.dup ?? '')}</span></button>`);
  chips.push(`<button class="tt-chip ${f.cover === 'missing' ? 'on' : ''}" data-kind="warn" type="button" data-chip="cover:missing">缺封面 <span class="num">${num(counts.cover_missing ?? '')}</span></button>`);
  chips.push(`<button class="tt-chip ${f.cover === 'ok' ? 'on' : ''}" type="button" data-chip="cover:ok">有封面 <span class="num">${num(counts.cover_ok ?? '')}</span></button>`);
  chips.push(`<button class="tt-chip ${f.product === 'yes' ? 'on' : ''}" type="button" data-chip="product:yes">有商品卡 <span class="num">${num(counts.product_yes ?? '')}</span></button>`);

  const selected = f.category;
  const visible = cats.slice(0, 8);
  if (selected && !visible.some((c) => c.name === selected)) {
    const hit = cats.find((c) => c.name === selected);
    if (hit) visible.push(hit);
  }
  for (const c of visible) {
    const isOn = selected === c.name || (selected === '' && c.name === '未分类' && f.category === '未分类');
    chips.push(`<button class="tt-chip ${isOn ? 'on' : ''}" type="button" data-chip="category:${encodeURIComponent(c.name)}">${esc(c.name)} <span class="num">${num(c.count)}</span></button>`);
  }
  $('chips').innerHTML = chips.join('');
  syncFilterCount();
  requestAnimationFrame(updateChipsFade);
}

function setFilter(patch) {
  Object.assign(state.filters, patch);
  state.page = 1;
  renderChips();
  loadItems();
}

function resetFilters(clearQuery = true) {
  state.filters = { ...DEFAULT_FILTERS };
  state.page = 1;
  if (clearQuery) {
    state.q = '';
    if ($('q')) $('q').value = '';
  }
  renderChips();
  loadItems();
}

function emptyHtml(title, text, action = '') {
  return `<div class="tt-empty">${IS.image}<strong>${esc(title)}</strong><p>${esc(text)}</p>${action}</div>`;
}

function cardHtml(it) {
  const src = it.cover_exists ? coverApi(it) : '';
  const kept = Number(it.kept) === 1;
  const dup = !!it.dup_of;
  let badge = '';
  if (dup) badge = '<span class="tt-badge cap">重复</span>';
  else if (!kept) badge = '<span class="tt-badge cap">配额剔除</span>';
  else if (coverSourceOf(it) === 'first_frame') badge = '<span class="tt-badge temp">临时首帧</span>';
  else if (!it.cover_exists) badge = '<span class="tt-badge miss">缺封面</span>';
  const metrics = [];
  if (it.plays !== null && it.plays !== undefined) metrics.push(`<span>${IS.play}${esc(compact(it.plays))}</span>`);
  if (it.likes !== null && it.likes !== undefined) metrics.push(`<span>${IS.heart}${esc(compact(it.likes))}</span>`);
  if (it.comments !== null && it.comments !== undefined) metrics.push(`<span>${IS.comment}${esc(compact(it.comments))}</span>`);
  const metricHtml = metrics.length ? metrics.join('') : '<span style="color:#666">指标待补</span>';
  const product = it.product_title
    ? `<span class="tt-product-line">${esc(it.product_title)}</span>`
    : '<span class="tt-product-line empty">未挂商品</span>';
  return `<article class="tt-card" role="button" tabindex="0" data-id="${it.id}" aria-label="${esc(it.title || '无标题')}">
    <div class="tt-thumb">
      <div class="tt-thumb-empty">${IS.image}<strong>缺封面</strong><span>不补占位图</span><em>SNAPSHOT ONLY</em></div>
      ${src ? `<img src="${esc(src)}" loading="eager" decoding="async" alt="" onerror="this.remove()">` : ''}
      ${badge}
      ${it.plays !== null && it.plays !== undefined ? `<span class="tt-plays">${IS.play}${esc(compact(it.plays))}</span>` : ''}
      ${duration(it.duration_s) ? `<span class="tt-duration">${esc(duration(it.duration_s))}</span>` : ''}
    </div>
    <div class="tt-card-body">
      <p class="tt-card-title">${esc(it.title || '无标题')}</p>
      <div class="tt-card-sub"><span class="author">${esc(authorOf(it))}</span><span class="dot">·</span><span class="time">${esc(shortDate(it.pub_time))}</span></div>
      <div class="tt-card-metrics">${metricHtml}</div>
      ${product}
    </div>
  </article>`;
}

function statusChips(it) {
  const chips = [];
  if (Number(it.kept) === 1) chips.push('<span class="tt-state ok">保留</span>');
  else if (it.dup_of) chips.push('<span class="tt-state bad">重复</span>');
  else chips.push('<span class="tt-state warn">配额</span>');
  if (!it.cover_exists) chips.push('<span class="tt-state dim">缺封面</span>');
  else if (coverSourceOf(it) === 'first_frame') chips.push('<span class="tt-state warn">临时首帧</span>');
  return chips.join(' ');
}

function tableHtml() {
  const rows = state.items;
  return `<div class="tt-table-shell">
    <div class="tt-table-hint" id="table-hint" hidden>左右滑动查看全部列 · 状态 / 发布时间在右侧</div>
    <div class="tt-table-wrap"><table class="tt-table">
    <thead><tr><th>视频</th><th>作者</th><th>类目 / 商品</th><th class="num">播放 / 赞</th><th class="num">互动率</th><th>状态</th><th>发布</th></tr></thead>
    <tbody>${rows.map((it) => {
      const src = it.cover_exists ? coverApi(it) : '';
      return `<tr data-id="${it.id}" tabindex="0" aria-label="打开详情：${esc(it.title || '无标题')}">
        <td><div class="title-cell">
          <div class="mini-thumb ${src ? '' : 'empty'}">${src ? `<img src="${esc(src)}" loading="eager" decoding="async" alt="" onerror="this.parentNode.classList.add('empty');this.remove()">` : '无图'}</div>
          <div><div class="title-line">${esc(it.title || '无标题')}</div><div class="muted" style="font-size:10px">#${it.id} · ${esc(it.video_id)}</div></div>
        </div></td>
        <td>${esc(authorOf(it))}<div class="muted" style="font-size:10px">粉丝 ${esc(compact(it.fans_cnt) || '待补')}</div></td>
        <td>${esc(it.category_name || '未分类')}<div class="muted" style="font-size:10px;max-width:210px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(it.product_title || '未挂商品')}</div></td>
        <td class="num">${esc(compact(it.plays) || '待补')}<div class="muted" style="font-size:10px">赞 ${esc(compact(it.likes) || '待补')}</div></td>
        <td class="num">${esc(pct(it.interaction_rate))}</td>
        <td>${statusChips(it)}</td>
        <td class="muted" style="white-space:nowrap">${esc(shortDate(it.pub_time))}</td>
      </tr>`;
    }).join('')}</tbody></table></div>
  </div>`;
}

function updateTableHint() {
  const hint = $('table-hint');
  const wrap = document.querySelector('.tt-table-wrap');
  if (!hint) return;
  hint.hidden = !wrap || wrap.scrollWidth - wrap.clientWidth <= 4;
}

function renderPager(total) {
  const pages = Math.max(1, Math.ceil(total / state.size));
  if (total <= state.size) { $('pager').innerHTML = total ? `<span class="tt-pageinfo">${num(total)} 条 · 单页</span>` : ''; return; }
  const cur = Math.min(state.page, pages);
  const nums = [];
  const start = Math.max(1, cur - 2);
  const end = Math.min(pages, start + 4);
  for (let i = start; i <= end; i += 1) nums.push(`<button class="tt-pagebtn ${i === cur ? 'on' : ''}" type="button" data-page="${i}">${i}</button>`);
  $('pager').innerHTML = `
    <button type="button" data-page="${cur - 1}" ${cur <= 1 ? 'disabled' : ''}>上一页</button>
    ${nums.join('')}
    <button type="button" data-page="${cur + 1}" ${cur >= pages ? 'disabled' : ''}>下一页</button>
    <span class="tt-pageinfo">${cur} / ${pages} 页 · 共 ${num(total)} 条</span>`;
}

function renderItems() {
  const box = $('items');
  if (state.loading) {
    box.innerHTML = '<div class="tt-loading"><span class="tt-spinner"></span>正在读取采集条目…</div>';
    $('pager').innerHTML = '';
    return;
  }
  if (state.error) {
    box.innerHTML = emptyHtml('读取失败', state.error, '<button class="tt-btn" type="button" data-retry="items">重试</button>');
    $('pager').innerHTML = '';
    $('items-meta').textContent = '';
    return;
  }
  const total = Number(state.meta?.total ?? state.items.length);
  $('items-meta').textContent = total ? `${num(total)} 条 · 第 ${state.page} / ${Math.max(1, Math.ceil(total / state.size))} 页` : '0 条';
  if (!state.items.length) {
    if (state.q || activeFilterCount()) {
      box.innerHTML = emptyHtml('没有匹配的条目', '换个关键词，或者把筛选清掉再试。', '<button class="tt-btn" type="button" data-retry="reset">清空筛选</button>');
    } else {
      box.innerHTML = emptyHtml('还没有采集条目', '把 KOLSprite 导出的 JSON 放进 data/collect，或从关键词组开一轮；导入后才会有真实计数。', '<button class="tt-btn primary" type="button" data-retry="import">导入第一份快照</button>');
    }
    $('pager').innerHTML = '';
    return;
  }
  box.innerHTML = state.view === 'table' ? tableHtml() : `<div class="tt-grid">${state.items.map(cardHtml).join('')}</div>`;
  if (state.view === 'table') updateTableHint();
  renderPager(total);
}

/* ---------------- 素材库（封面墙 + 大图观看） ---------------- */

function libMissingHtml(label = '文件不在本地') {
  return `<div class="ttl-missing">${IS.image}<b>缺封面</b><span>${esc(label)}</span></div>`;
}

function libTitle(it) { return it.title || '（无标题）'; }

function libTile(it) {
  const title = libTitle(it);
  const length = duration(it.duration_s);
  return `<button class="ttl-tile" type="button" data-lib-id="${it.id}" aria-label="查看：${esc(title.slice(0, 40))}">
    <div class="ttl-media">
      <img src="${esc(coverApi(it))}" alt="" loading="lazy" decoding="async" />
      ${length ? `<span class="ttl-dur">${esc(length)}</span>` : ''}
      <span class="ttl-hover">${esc(title)}</span>
    </div>
  </button>`;
}

function libSkeleton() {
  return Array.from({ length: 12 }, () => '<div class="ttl-tile skel"><div class="ttl-media"></div></div>').join('');
}

function renderLibrary() {
  const box = $('lib-grid');
  const empty = $('lib-empty');
  const meta = $('lib-meta');
  if (state.libLoading) {
    box.innerHTML = libSkeleton();
    empty.hidden = true;
    meta.textContent = '正在读取封面…';
    return;
  }
  if (state.libError) {
    box.innerHTML = '';
    empty.hidden = false;
    empty.querySelector('h3').textContent = '素材库没读出来';
    empty.querySelector('p').textContent = state.libError;
    const btn = empty.querySelector('button');
    btn.hidden = true;
    meta.textContent = '—';
    return;
  }
  const list = state.libItems;
  const total = Number(state.libTotal) || list.length;
  meta.textContent = total > list.length
    ? `${num(list.length)} / ${num(total)} 张`
    : (state.q ? `${num(list.length)} / ${num(total)} 张` : `${num(list.length)} 张`);
  if (!list.length) {
    box.innerHTML = '';
    empty.hidden = false;
    const hasQuery = !!state.q.trim();
    empty.querySelector('h3').textContent = hasQuery ? '没有匹配的封面' : '素材库还是空的';
    empty.querySelector('p').textContent = hasQuery
      ? '换个关键词再搜；或回采集条目看全部条目。'
      : '先在「采集条目」导入一份快照，或给缺封面的条目补一次封面；有本地封面后这里才会出现。';
    const btn = empty.querySelector('button');
    btn.hidden = false;
    btn.textContent = hasQuery ? '清掉搜索' : '去采集条目';
    btn.dataset.libAction = hasQuery ? 'clear' : 'items';
    return;
  }
  empty.hidden = true;
  box.innerHTML = list.map(libTile).join('');
}

async function loadLibrary() {
  const seq = ++state.libSeq;
  state.libLoading = true;
  state.libError = '';
  state.libItems = [];
  state.libQ = state.q;
  renderLibrary();

  const limit = 200;
  const buildParams = (page) => {
    const params = new URLSearchParams({
      page: String(page), size: String(limit), sort: 'collected_at', order: 'desc', cover: 'ok',
    });
    if (state.q) params.set('q', state.q);
    return params;
  };
  try {
    const first = await api(`/api/v1/m6/video_items?${buildParams(1)}`);
    if (seq !== state.libSeq) return;
    let rows = Array.isArray(first.data) ? first.data : [];
    const total = Number(first.meta && first.meta.total) || rows.length;
    let page = 2;
    while (rows.length < total && page <= 10) {
      if (seq !== state.libSeq) return;
      const next = await api(`/api/v1/m6/video_items?${buildParams(page)}`);
      const more = Array.isArray(next.data) ? next.data : [];
      if (!more.length) break;
      rows = rows.concat(more);
      page += 1;
    }
    state.libItems = rows
      .filter((it) => it.cover_exists)
      .sort((a, b) => Number(b.id) - Number(a.id));
    state.libTotal = total;
    state.libLoaded = true;
  } catch (err) {
    if (seq !== state.libSeq) return;
    state.libItems = [];
    state.libTotal = 0;
    state.libError = errText(err);
  } finally {
    if (seq === state.libSeq) {
      state.libLoading = false;
      renderLibrary();
      if (state.pendingLibId) {
        const id = state.pendingLibId;
        state.pendingLibId = null;
        openLibViewer(id);
      }
    }
  }
}

function libViewerEntry(item, index, total) {
  const title = libTitle(item);
  const length = duration(item.duration_s);
  const meta = [length, item.plays ? `${compact(item.plays)} 播放` : '', `采集 ${shortDate(item.collected_at)}`, coverSourceOf(item) === 'first_frame' ? '临时首帧' : '']
    .filter(Boolean).join(' · ');
  const letter = esc((item.author_handle || item.author_name || '?')
    .replace(/[^a-zA-Z0-9]/g, '').slice(0, 1).toUpperCase() || '?');
  return `<figure class="ttl-figure" data-lib-id="${item.id}">
    ${item.cover_exists
      ? `<img src="${esc(coverApi(item))}" alt="" />`
      : libMissingHtml('采集时没下载到封面，按实留白')}
    <figcaption class="ttl-figure-info">
      <div class="ttl-who">
        <span class="ttl-ava">${letter}</span>
        <b>@${esc(item.author_handle || item.author_name || 'unknown')}</b>
        <span>${esc(item.author_name || '')}</span>
      </div>
      ${meta ? `<p class="ttl-view-meta">${esc(meta)}</p>` : ''}
      <p class="ttl-view-title">${esc(title)}</p>
      <div class="ttl-view-actions">
        ${item.url
          ? `<a class="ttl-open" href="${esc(item.url)}" target="_blank" rel="noopener">在 TikTok 看原片 ${IS.external}</a>`
          : '<span class="ttl-open" style="background:#2a2a2e">无原片链接</span>'}
        <span class="ttl-index">${index + 1} / ${total}</span>
      </div>
    </figcaption>
  </figure>`;
}

function updateLibArrows() {
  const idx = state.libViewList.findIndex((x) => Number(x.id) === Number(state.libViewId));
  $('lib-btn-prev').disabled = idx <= 0;
  $('lib-btn-next').disabled = idx < 0 || idx >= state.libViewList.length - 1;
}

function openLibViewer(id) {
  const source = state.libItems;
  const index = source.findIndex((x) => Number(x.id) === Number(id));
  if (index < 0) return;
  state.libViewList = source;
  state.libViewId = Number(source[index].id);
  $('lib-viewer-stage').innerHTML = libViewerEntry(source[index], index, source.length);
  $('lib-viewer').hidden = false;
  document.body.style.overflow = 'hidden';
  updateLibArrows();
}

function closeLibViewer() {
  $('lib-viewer').hidden = true;
  $('lib-viewer-stage').innerHTML = '';
  state.libViewId = null;
  document.body.style.overflow = '';
}

function libStep(delta) {
  const index = state.libViewList.findIndex((x) => Number(x.id) === Number(state.libViewId));
  const next = state.libViewList[index + delta];
  if (!next) return;
  state.libViewId = Number(next.id);
  $('lib-viewer-stage').innerHTML = libViewerEntry(next, index + delta, state.libViewList.length);
  updateLibArrows();
}

async function loadItems() {
  const seq = ++state.seq;
  const query = state.q;
  state.loading = true;
  state.error = '';
  renderItems();
  const params = new URLSearchParams({ page: String(state.page), size: String(state.size) });
  if (state.q) params.set('q', state.q);
  const f = state.filters;
  for (const key of ['category', 'cover', 'product', 'dedupe', 'min_plays', 'min_likes', 'sort', 'order']) {
    if (f[key] !== '' && f[key] !== null && f[key] !== undefined && f[key] !== 'all') params.set(key, String(f[key]));
  }
  if (f.snapshot_id) params.set('snapshot_id', String(f.snapshot_id));
  try {
    const body = await api(`/api/v1/m6/video_items?${params}`);
    if (seq !== state.seq) return;
    state.items = body.data || [];
    state.meta = body.meta || {};
    state.page = Number(body.meta?.page || state.page);
    state.itemsQ = query;
  } catch (err) {
    if (seq !== state.seq) return;
    state.items = [];
    state.meta = { total: 0 };
    state.error = errText(err);
  } finally {
    if (seq === state.seq) {
      state.loading = false;
      renderItems();
    }
  }
}

async function loadStatus() {
  try {
    const body = await api('/api/v1/m6/video_status');
    state.status = body.data || {};
  } catch (err) {
    state.status = state.status || {};
    toast(`状态接口不可用：${errText(err)}`, 'bad');
  }
  renderStatus();
}

async function loadFacets() {
  try {
    const body = await api('/api/v1/m6/video_facets');
    state.facets = body.data || {};
  } catch (err) {
    state.facets = state.facets || {};
  }
  renderChips();
}

/* ---------------- 右侧详情抽屉 ---------------- */

function closeDrawer() {
  state.drawerId = null;
  $('drawer-root').innerHTML = '';
  const focusBack = lastDrawerFocus;
  lastDrawerFocus = null;
  if (focusBack && typeof focusBack.focus === 'function') {
    requestAnimationFrame(() => focusBack.focus({ preventScroll: true }));
  }
}

function drawerRow(key, value, empty = false) {
  return `<div class="tt-kv"><div class="k">${esc(key)}</div><div class="v ${empty ? 'empty' : ''}">${esc(value)}</div></div>`;
}

function renderDrawer(it) {
  const src = it.cover_exists ? coverApi(it) : safeUrl(it.cover_url);
  const hashtags = (() => {
    if (!it.hashtags) return [];
    try {
      const parsed = JSON.parse(it.hashtags);
      if (Array.isArray(parsed)) return parsed.map(String);
    } catch (err) { /* 不是 JSON 就按空格分 */ }
    return String(it.hashtags).split(/[\s,]+/).filter(Boolean);
  })();
  const missing = Array.isArray(it.missing_fields) ? it.missing_fields : [];
  const original = safeUrl(it.url);
  const product = it.product_title
    ? `<div class="tt-product-box"><div class="t">${esc(it.product_title)}</div><div class="p">${esc(it.product_currency || '')} ${esc(it.product_price || '待补')}</div><div class="m">商品ID ${esc(it.product_id || '待补')} · ${esc(it.category_name || '未分类')}</div></div>`
    : '<div class="tt-product-box"><div class="t" style="color:#888">未挂商品卡</div><div class="m">不以“待补”冒充商品</div></div>';
  $('drawer-root').innerHTML = `
    <div class="tt-overlay" data-close-drawer></div>
    <aside class="tt-drawer" role="dialog" aria-modal="true" aria-label="视频详情">
      <button class="tt-drawer-close" type="button" data-close-drawer aria-label="关闭">${IS.close}</button>
      <div class="tt-drawer-hero">
        <div class="empty"></div>
        ${src ? `<img src="${esc(src)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()">` : ''}
        <div class="tt-drawer-head">
          <div class="tt-drawer-kicker">PUBLIC SNAPSHOT · #${it.id}</div>
          <h2 class="tt-drawer-title">${esc(it.title || '无标题')}</h2>
          <div class="tt-drawer-author"><b>${esc(authorOf(it))}</b><span>粉丝 ${esc(compact(it.fans_cnt) || '待补')}</span><span>·</span><span>${esc(shortDate(it.pub_time))}</span></div>
        </div>
      </div>
      <div class="tt-drawer-body">
        <div class="tt-kpis">
          <div class="tt-kpi"><div class="v">${esc(compact(it.plays) || (it.plays === 0 ? '0' : '待补'))}</div><div class="k">播放</div></div>
          <div class="tt-kpi"><div class="v">${esc(compact(it.likes) || (it.likes === 0 ? '0' : '待补'))}</div><div class="k">点赞</div></div>
          <div class="tt-kpi"><div class="v">${esc(compact(it.comments) || (it.comments === 0 ? '0' : '待补'))}</div><div class="k">评论</div></div>
          <div class="tt-kpi"><div class="v">${esc(pct(it.interaction_rate))}</div><div class="k">互动率</div></div>
        </div>

        <div class="tt-drawer-section"><h3>数据明细</h3>
          ${drawerRow('分享', it.shares === null || it.shares === undefined ? '待补' : num(it.shares), it.shares === null || it.shares === undefined)}
          ${drawerRow('收藏', it.collects === null || it.collects === undefined ? '待补' : num(it.collects), it.collects === null || it.collects === undefined)}
          ${drawerRow('时长', duration(it.duration_s) || '待补', !duration(it.duration_s))}
          ${drawerRow('发布时间', timeText(it.pub_time), !it.pub_time)}
          ${drawerRow('采集时间', timeText(it.collected_at), !it.collected_at)}
          ${drawerRow('类目', it.category_name || '待补', !it.category_name)}
          ${drawerRow('去重', Number(it.kept) === 1 ? '保留' : (it.dup_of ? '重复' : '配额剔除'), false)}
          ${it.dedupe_reason ? drawerRow('去重原因', it.dedupe_reason) : ''}
        </div>

        <div class="tt-drawer-section"><h3>商品</h3>${product}</div>

        <div class="tt-drawer-section"><h3>Hashtag</h3>
          ${hashtags.length ? `<div class="tt-hashtags">${hashtags.map((h) => `<span class="tt-hashtag">${esc(h)}</span>`).join('')}</div>` : '<div class="tt-kv"><div class="v empty">待补</div></div>'}
        </div>

        <div class="tt-drawer-section"><h3>数据完整度</h3>
          ${drawerRow('封面来源', coverSourceLabel(it), !it.cover_exists)}
          ${coverSourceOf(it) === 'first_frame' ? '<div class="tt-drawer-note">临时封面：视频首帧截图，非官方封面；仅用于本地识别，不当作官方封面或发布素材。</div>' : ''}
          ${missing.length ? drawerRow('缺项', missing.join('、')) : drawerRow('缺项', '无（按已入库字段检查）')}
          ${it.error_code ? drawerRow('错误码', `${it.error_code}${it.error_message ? ` · ${it.error_message}` : ''}`) : ''}
          ${drawerRow('来源', it.source || '待补', !it.source)}
        </div>

        <div class="tt-drawer-actions">
          ${original ? `<a class="tt-btn primary" href="${esc(original)}" target="_blank" rel="noopener">原片 ${IS.external}</a>` : '<button class="tt-btn" type="button" disabled>无原片链接</button>'}
          <button class="tt-btn" type="button" data-copy="${esc(it.url || '')}">复制链接</button>
          <button class="tt-btn" type="button" data-copy="${esc(it.video_id || '')}">复制 video_id</button>
          ${it.has_case ? '<a class="tt-btn" href="/pages/爆款视频库.html">看案例</a>' : '<button class="tt-btn" type="button" disabled>暂无案例</button>'}
        </div>
        <div class="tt-drawer-note">详情只来自公开快照元数据；没有逐帧审看，不推断镜头、口播或转化。许可：${esc(it.license_note || '公开页面学习研究，不二次发布原片')}</div>
      </div>
    </aside>`;
  requestAnimationFrame(() => $('drawer-root').querySelector('.tt-drawer-close')?.focus({ preventScroll: true }));
}

async function openDrawer(id) {
  if (!id) return;
  if (!$('drawer-root').innerHTML && document.activeElement && document.activeElement !== document.body) {
    lastDrawerFocus = document.activeElement;
  }
  state.drawerId = id;
  $('drawer-root').innerHTML = `<div class="tt-overlay" data-close-drawer></div><aside class="tt-drawer" role="dialog" aria-modal="true" aria-label="视频详情"><button class="tt-drawer-close" type="button" data-close-drawer aria-label="关闭">${IS.close}</button><div class="tt-loading" style="height:220px"><span class="tt-spinner"></span>读取详情…</div></aside>`;
  requestAnimationFrame(() => $('drawer-root').querySelector('.tt-drawer-close')?.focus({ preventScroll: true }));
  try {
    const body = await api(`/api/v1/m6/video_item?id=${encodeURIComponent(id)}`);
    if (state.drawerId === id) renderDrawer(body.data);
  } catch (err) {
    if (state.drawerId === id) $('drawer-root').innerHTML = `<div class="tt-overlay" data-close-drawer></div><aside class="tt-drawer" role="dialog" aria-modal="true" aria-label="视频详情"><button class="tt-drawer-close" type="button" data-close-drawer aria-label="关闭">${IS.close}</button><div class="tt-empty" style="border:0">${IS.alert}<strong>详情读取失败</strong><p>${esc(errText(err))}</p><button class="tt-btn" type="button" data-close-drawer>关闭</button></div></aside>`;
    requestAnimationFrame(() => $('drawer-root').querySelector('.tt-drawer-close')?.focus({ preventScroll: true }));
  }
}

/* ---------------- 关键词组 ---------------- */

function roundStatus(status) {
  return ({ observing: '观察中', finished: '已完成', failed: '失败', open: '进行中' })[status] || status || '待补';
}
function groupStatus(status) {
  return ({ active: '启用', paused: '暂停', archived: '归档' })[status] || status || '待补';
}

function groupsHtml() {
  if (!state.groups.length) {
    return emptyHtml('还没有关键词组', '先建一个组，再按关键词跑快照。组里只记真实轮次，没有采集就显示“待采”。', '<button class="tt-btn primary" type="button" data-group-new>新建关键词组</button>');
  }
  return `<div class="tt-groups">${state.groups.map((g) => {
    const rounds = Array.isArray(g.rounds) ? g.rounds : [];
    return `<section class="tt-group">
      <div class="tt-group-head">
        <div>
          <h3 class="tt-group-name">${esc(g.name)}</h3>
          <div class="tt-group-kws">${(g.keywords || []).map((k) => `<span class="tt-group-kw">${esc(k)}</span>`).join('') || '<span class="tt-group-kw">无关键词</span>'}</div>
        </div>
        <div class="tt-group-meta">目标 ${num(g.target_per_keyword)}/词<br>${rounds.length} 轮 · ${esc(groupStatus(g.status))}</div>
      </div>
      <div class="tt-rounds">
        ${rounds.length ? `<div class="tt-round-head"><span>关键词 / 轮次</span><span>入库</span><span>保留</span><span>重复</span><span>配额</span><span>结构</span><span>完成</span></div>` : ''}
        ${rounds.length ? rounds.map((r) => {
          const collected = Number(r.collected || 0);
          const kept = Number(r.kept || 0);
          const dup = Number(r.dup || 0);
          const capped = Math.max(0, collected - kept - dup);
          const keptW = collected ? Math.round((kept / collected) * 100) : 0;
          return `<div class="tt-round" ${r.snapshot_id ? `data-round-snap="${r.snapshot_id}"` : ''}>
            <div class="kw">${esc(r.keyword || '待补')} <span style="color:#666">· R${r.round_no}</span></div>
            <div class="num">${collected ? num(collected) : '<span style="color:#666">待采</span>'}</div>
            <div class="num"><strong>${collected ? num(kept) : '待补'}</strong></div>
            <div class="num dup">${collected ? num(dup) : '待补'}</div>
            <div class="num">${collected ? num(capped) : '待补'}</div>
            <div class="bar" title="保留 / 入库"><i style="width:${keptW}%"></i><b style="width:${collected ? Math.round((dup / collected) * 100) : 0}%"></b></div>
            <div class="time">${esc(roundStatus(r.status))}<br>${esc(timeText(r.finished_at || r.started_at))}</div>
          </div>`;
        }).join('') : '<div class="tt-round-empty">这个组还没有轮次。下一轮从快照导入开始，collected/kept/dup 按真实批次回填。</div>'}
      </div>
    </section>`;
  }).join('')}</div>`;
}

async function loadGroups() {
  try {
    const body = await api('/api/v1/ops/collect_groups');
    state.groups = body.data || [];
  } catch (err) {
    state.groups = [];
    if (state.tab === 'groups') toast(`关键词组读取失败：${errText(err)}`, 'bad');
  }
  $('groups').innerHTML = groupsHtml();
  updateTabCounts();
}

/* ---------------- 快照收件箱 ---------------- */

function sizeText(bytes) {
  const n = Number(bytes || 0);
  if (!n) return '大小未知';
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.round(n / 1024)} KB`;
}

function snapshotFileRow(f) {
  const status = f.status;
  const cls = status === 'bad' ? 'status-bad' : '';
  const label = status === 'imported' ? '<span class="tt-state ok">已导入</span>' : status === 'bad' ? '<span class="tt-state bad">坏文件</span>' : '<span class="tt-state dim">新文件</span>';
  const count = status === 'imported' ? num(f.imported_count) : '待导入';
  const kept = status === 'imported' ? num(f.kept_count) : '待补';
  const action = status === 'imported'
    ? `<button class="tt-btn ghost" type="button" data-view-snap="${f.snapshot_id}">看这批</button><button class="tt-btn" type="button" data-import="${esc(f.name)}">重新导入</button>`
    : `<button class="tt-btn primary" type="button" data-import="${esc(f.name)}">${status === 'bad' ? '重试' : '导入'}</button>`;
  return `<div class="tt-snap ${cls}">
    <div class="tt-snap-name">
      <span class="tt-snap-icon">${IS.file}</span>
      <div style="min-width:0"><div class="tt-snap-title">${esc(f.name)}</div><div class="tt-snap-sub">${esc(f.keyword_guess || '关键词待补')} · ${esc(sizeText(f.size))} · ${esc(timeText(f.mtime))}${f.total ? ` · 源结果 ${num(f.total)}${Number(f.total) !== Number(f.items) ? ` · 本文件 ${num(f.items)}` : ''}` : ''}</div></div>
    </div>
    <div class="num">${count}<small>入库</small></div>
    <div class="num hide-sm">${kept}<small>保留</small></div>
    <div class="num hide-sm">${status === 'imported' ? num(Math.max(0, Number(f.imported_count || 0) - Number(f.kept_count || 0))) : '待补'}<small>重复/配额</small></div>
    <div class="actions">${label}${action}</div>
    ${f.error ? `<p class="tt-snap-err">${esc(f.error)}</p>` : ''}
  </div>`;
}

function failedSnapshotRow(s) {
  return `<div class="tt-snap status-bad">
    <div class="tt-snap-name"><span class="tt-snap-icon">${IS.alert}</span><div style="min-width:0"><div class="tt-snap-title">${esc(s.snapshot_ref || `快照 #${s.id}`)}</div><div class="tt-snap-sub">${esc(s.keyword || '无关键词')} · ${esc(timeText(s.created_at))}</div></div></div>
    <div class="num">—<small>入库</small></div>
    <div class="num hide-sm">—<small>保留</small></div>
    <div class="num hide-sm">—<small>指标</small></div>
    <div class="actions"><span class="tt-state bad">失败</span></div>
    ${s.error_message ? `<p class="tt-snap-err">${esc(s.error_code || '')} · ${esc(s.error_message)}</p>` : ''}
  </div>`;
}

function snapshotsHtml() {
  const files = state.files;
  const orphanFailed = (state.snapshots || []).filter((s) => s.status === 'failed' && !files.some((f) => f.name === s.snapshot_ref));
  const newCount = files.filter((f) => f.status === 'new').length;
  const badCount = files.filter((f) => f.status === 'bad').length;
  return `<div class="tt-inbox">
      <span>${IS.file}</span>
      <div class="text"><strong>收件箱：${files.length} 个文件</strong><span>${newCount} 个新文件 · ${badCount} 个坏文件 · ${orphanFailed.length} 条失败记录；扫描目录不会自动写库</span></div>
    </div>
    <div class="tt-snap-list">
      ${files.length ? files.map(snapshotFileRow).join('') : '<div class="tt-empty small">' + IS.file + '<strong>收件箱是空的</strong><p>把 KOLSprite 导出的 JSON 放进 data/collect，再点“重新扫描”。</p></div>'}
      ${orphanFailed.length ? `<div class="tt-section-head" style="margin-top:8px"><div><h2 style="font-size:15px">失败记录</h2><p>失败也落库；没有指标列，不补 0。</p></div></div>${orphanFailed.map(failedSnapshotRow).join('')}` : ''}
    </div>`;
}

async function refreshSnapshotData() {
  const [snapBody, fileBody] = await Promise.all([
    api('/api/v1/m6/video_snapshots'),
    api('/api/v1/m6/snapshot_files'),
  ]);
  state.snapshots = snapBody.data || [];
  state.files = fileBody.data || [];
  state.snapshotDir = fileBody.meta?.dir || '';
  return { snapshots: state.snapshots, files: state.files };
}

async function loadSnapshots() {
  try {
    await refreshSnapshotData();
    $('snapshot-dir').textContent = state.snapshotDir ? `扫描目录：${state.snapshotDir}` : '扫描 data/collect 下的 JSON；导入前不写库。';
    $('snapshots').innerHTML = snapshotsHtml();
  } catch (err) {
    $('snapshots').innerHTML = emptyHtml('收件箱读取失败', errText(err), '<button class="tt-btn" type="button" data-rescan>重试</button>');
  }
  updateTabCounts();
}

/* ---------------- modal ---------------- */

function openModal(html, cls = '') {
  if (!lastModalFocus && document.activeElement && document.activeElement !== document.body) {
    lastModalFocus = document.activeElement;
  }
  const titleMatch = /<h2[^>]*>([\s\S]*?)<\/h2>/.exec(html);
  const label = titleMatch ? titleMatch[1].replace(/<[^>]+>/g, '').trim().slice(0, 32) : '采集台对话框';
  $('modal-root').innerHTML = `<div class="tt-modal-overlay" data-modal-overlay><div class="tt-modal ${cls}" role="dialog" aria-modal="true" aria-label="${esc(label || '采集台对话框')}">${html}</div></div>`;
  requestAnimationFrame(() => {
    const box = $('modal-root').querySelector('.tt-modal');
    const first = box && box.querySelector('input:not([disabled]),select:not([disabled]),textarea:not([disabled]),button:not([disabled]),a[href]');
    if (first) first.focus({ preventScroll: true });
  });
}

function closeModal() {
  const root = $('modal-root');
  if (!root.innerHTML) return;
  root.innerHTML = '';
  const pending = confirmResolve;
  confirmResolve = null;
  if (pending) pending(false);
  const focusBack = lastModalFocus;
  lastModalFocus = null;
  if (focusBack && typeof focusBack.focus === 'function') {
    requestAnimationFrame(() => focusBack.focus({ preventScroll: true }));
  }
}

function finishConfirm(value) {
  const resolve = confirmResolve;
  confirmResolve = null;
  closeModal();
  if (resolve) resolve(value);
}

function askConfirm(title, body, confirmText = '确认') {
  return new Promise((resolve) => {
    confirmResolve = resolve;
    openModal(`${modalHead(title, '这次会改动已入库数据，确认后再执行。')}<div class="tt-confirm-body">${body}</div>
      <div class="tt-modal-actions">
        <button class="tt-btn ghost" id="confirm-no" type="button">取消</button>
        <button class="tt-btn primary" id="confirm-yes" type="button">${IS.alert}${esc(confirmText)}</button>
      </div>`);
    requestAnimationFrame(() => $('confirm-no')?.focus({ preventScroll: true }));
    $('confirm-no').addEventListener('click', () => finishConfirm(false));
    $('confirm-yes').addEventListener('click', () => finishConfirm(true));
  });
}

function modalHead(title, sub) {
  return `<div class="tt-modal-head"><div><h2>${esc(title)}</h2><p>${esc(sub)}</p></div><button class="tt-modal-close" type="button" data-close-modal aria-label="关闭">${IS.close}</button></div>`;
}

function importModalHtml(files, preselect = '') {
  const canStart = files.some((f) => f.name === preselect);
  const rows = files.map((f) => {
    const status = f.status;
    const st = status === 'imported' ? '已导入' : status === 'bad' ? '坏文件' : '新文件';
    return `<label><input type="radio" name="snapshot" value="${esc(f.name)}" data-status="${esc(status)}" data-count="${esc(f.imported_count || 0)}" ${f.name === preselect ? 'checked' : ''}>
      <span class="name">${esc(f.name)}</span><span class="st">${st} · ${esc(sizeText(f.size))}${status === 'imported' ? ` · 入库 ${num(f.imported_count)}` : ''}</span></label>`;
  }).join('');
  return `${modalHead('导入快照', '只从 data/collect 读取 JSON；先入库，再显示真实条数与封面结果。缺封面不补占位图。')}
    <div class="tt-field"><label>快照文件</label>
      ${files.length ? `<div class="tt-filepick">${rows}</div>` : '<p class="tt-muted" style="font-size:11px">目录里还没有 JSON。先上传一份，或把文件放进 data/collect。</p>'}
      <div id="import-warn" class="tt-import-warn" hidden></div>
      <div class="tt-import-note">没有新文件时不会默认选中已导入文件；再次导入同一文件会更新原记录，不新增行。</div>
    </div>
    <div class="tt-field"><label for="import-keyword">关键词（可选）</label><input id="import-keyword" type="text" placeholder="留空则从文件名猜，如 storage box">
      <div class="hint">关键词只用于归组，不改写标题，也不生成指标。</div>
    </div>
    <div class="tt-field" style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
      <div><label for="import-limit">只导前 N 条（0 = 全部）</label><input id="import-limit" type="number" min="0" step="1" value="0"></div>
      <div><label>封面</label><label class="tt-check" style="margin-top:8px"><input id="import-covers" type="checkbox" checked> 下载封面并算 pHash（best effort，失败保留错误码）</label></div>
    </div>
    <label class="tt-upload-zone" for="snapshot-upload">${IS.upload}<span>或上传一个 JSON（最大 50MB；同名不覆盖）</span><input id="snapshot-upload" type="file" accept=".json,application/json"></label>
    <div id="import-msg" class="tt-inline-err" hidden></div>
    <div class="tt-modal-actions">
      <button class="tt-btn ghost" type="button" data-close-modal>取消</button>
      <button class="tt-btn primary" id="import-go" type="button" ${canStart ? '' : 'disabled'}>${IS.file}开始导入</button>
    </div>`;
}

async function openImportModal(preselect = '') {
  openModal(`<div class="tt-loading" style="min-height:320px"><span class="tt-spinner"></span>扫描收件箱…</div>`);
  try {
    const { files } = await refreshSnapshotData();
    openModal(importModalHtml(files, preselect || (files.find((f) => f.status === 'new')?.name || '')));
    bindImportModal();
  } catch (err) {
    openModal(`${modalHead('导入快照', '读取失败')}<div class="tt-empty" style="border:0">${IS.alert}<strong>收件箱读取失败</strong><p>${esc(errText(err))}</p></div><div class="tt-modal-actions"><button class="tt-btn" data-close-modal type="button">关闭</button></div>`);
  }
}

function importResultHtml(d, file) {
  const raw = Number(d.raw || 0);
  const imported = Number(d.imported || 0);
  const skipped = Number(d.skipped_no_id || 0) + Number(d.skipped_no_url || 0);
  const snapshotId = d.snapshot && d.snapshot.id ? Number(d.snapshot.id) : 0;
  return `${modalHead('导入结果', '本次导入的真实计数；缺封面不补占位图，重复/配额是全库统计。')}
    <div class="tt-import-result">
      <div class="tt-import-result-file">${esc(file || '当前快照')}</div>
      <div class="tt-kpis">
        <div class="tt-kpi"><div class="v">${num(raw)}</div><div class="k">本文件条数</div></div>
        <div class="tt-kpi"><div class="v">${num(imported)}</div><div class="k">本次入库</div></div>
        <div class="tt-kpi"><div class="v">${num(d.inserted)}</div><div class="k">新增</div></div>
        <div class="tt-kpi"><div class="v">${num(d.updated)}</div><div class="k">更新</div></div>
        <div class="tt-kpi"><div class="v">${num(d.covers_ok)}</div><div class="k">封面成功</div></div>
        <div class="tt-kpi"><div class="v">${num(d.covers_miss)}</div><div class="k">封面缺失</div></div>
        <div class="tt-kpi"><div class="v">${num(d.dup)}</div><div class="k">全库重复</div></div>
        <div class="tt-kpi"><div class="v">${num(d.capped)}</div><div class="k">全库配额剔除</div></div>
      </div>
      <div class="tt-import-result-lines">
        <div>本次跳过：缺 id ${num(d.skipped_no_id)} 条 · 缺链接 ${num(d.skipped_no_url)} 条</div>
        <div>导入后全库保留：${num(d.kept)} 条${skipped ? `；跳过项不会补 0` : ''}</div>
        ${Number(d.covers_miss || 0) ? '<div>封面缺失会保留 error_code，详情抽屉可查；不生成占位图。</div>' : ''}
      </div>
      <div class="tt-modal-actions">
        <button class="tt-btn ghost" type="button" data-close-modal>完成</button>
        ${snapshotId ? `<button class="tt-btn primary" type="button" id="ir-view">看这批</button>` : ''}
      </div>
    </div>`;
}

function bindImportModal() {
  const upload = $('snapshot-upload');
  if (upload) upload.addEventListener('change', async () => {
    const file = upload.files && upload.files[0];
    if (!file) return;
    const zone = upload.closest('.tt-upload-zone');
    if (zone) zone.innerHTML = `<span class="tt-spinner"></span><span>正在上传 ${esc(file.name)}…</span>`;
    const fd = new FormData();
    fd.append('file', file);
    try {
      const resp = await fetch('/api/v1/m6/snapshot_upload', { method: 'POST', body: fd });
      const body = await resp.json();
      if (!body.ok) throw new Error((body.error && body.error.message) || '上传失败');
      toast(`已上传：${body.data.name}（${body.data.items} 条）`, 'good');
      state.files = [];
      await openImportModal(body.data.name);
    } catch (err) {
      toast(`上传失败：${errText(err)}`, 'bad');
      await openImportModal(file.name);
    }
  });
  const go = $('import-go');
  if (!go) return;
  const warn = $('import-warn');
  const radios = Array.from(document.querySelectorAll('#modal-root input[name="snapshot"]'));
  const syncImportState = () => {
    const checked = radios.find((r) => r.checked);
    go.disabled = !checked;
    if (!warn) return;
    if (!checked) {
      warn.hidden = true;
      warn.textContent = '';
      return;
    }
    if (checked.dataset.status === 'imported') {
      warn.hidden = false;
      warn.innerHTML = `${IS.alert}<span>该文件已导入 ${num(Number(checked.dataset.count || 0))} 条。再次导入会按 video_id 更新原记录，不新增行；只有确实要覆盖旧数据时才继续。</span>`;
    } else {
      warn.hidden = true;
      warn.textContent = '';
    }
  };
  radios.forEach((r) => r.addEventListener('change', syncImportState));
  syncImportState();
  go.addEventListener('click', async () => {
    const checked = document.querySelector('#modal-root input[name="snapshot"]:checked');
    if (!checked) { toast('先选一个快照文件', 'bad'); return; }
    const covers = $('import-covers') ? $('import-covers').checked : true;
    const keyword = $('import-keyword') ? $('import-keyword').value.trim() : '';
    const limit = Number($('import-limit')?.value || 0);
    go.disabled = true;
    go.innerHTML = `<span class="tt-spinner"></span>${covers ? '导入中（含封面）…' : '导入中…'}`;
    try {
      const body = await api('/api/v1/m6/collect_snapshot', { method: 'POST', body: {
        snapshot: checked.value, keyword: keyword || undefined, limit: limit || undefined, download_covers: covers,
      }});
      const d = body.data;
      state.files = [];
      await Promise.all([loadStatus(), loadFacets(), loadItems(), loadGroups(), loadSnapshots()]);
      openModal(importResultHtml(d, checked.value));
      const view = $('ir-view');
      if (view) view.addEventListener('click', () => {
        closeModal();
        if (d.snapshot && d.snapshot.id) {
          setFilter({ snapshot_id: Number(d.snapshot.id) });
          switchTab('items');
        }
      });
    } catch (err) {
      const msg = $('import-msg');
      if (msg) { msg.hidden = false; msg.textContent = errText(err); }
      toast(`导入失败：${errText(err)}`, 'bad');
      go.disabled = false;
      go.innerHTML = `${IS.file}开始导入`;
    }
  });
}

function openUrlModal() {
  openModal(`${modalHead('单链接采集 · 未接入', '当前版本没有接入需要 cookie/代理的单链接适配器；这里只做说明，不写失败记录。')}
    <div class="tt-empty" style="border:0;min-height:180px;padding:12px 0">
      ${IS.alert}
      <strong>请从快照导入开始</strong>
      <p>单链接按钮不会产生任何视频指标，也不应把失败记录混进采集库。需要单条视频时，先在 KOLSprite 取公开快照，再走「导入快照」。</p>
    </div>
    <div class="tt-modal-actions"><button class="tt-btn primary" type="button" data-close-modal>知道了</button></div>`);
}

function option(value, label, selected) {
  return `<option value="${esc(value)}" ${String(selected) === String(value) ? 'selected' : ''}>${esc(label)}</option>`;
}

function openFilterModal() {
  const f = state.filters;
  const cats = state.facets?.categories || [];
  const snaps = (state.facets?.snapshots || []).filter((x) => x.status === 'ready' && Number(x.item_count) > 0);
  const snapRef = (x) => String(x.snapshot_ref || `批次 #${x.id}`).replace(/_raw\.json$|\.json$/i, '');
  const selectedSnap = snaps.some((x) => String(x.id) === String(f.snapshot_id)) ? f.snapshot_id : '';
  openModal(`${modalHead('筛选', '组合条件只查已入库字段；空值保留“待补”，不会被当成 0。')}
    <div class="tt-filter-grid">
      <div class="tt-field"><label>归属</label><select id="f-dedupe">
        ${option('all', '全部', f.dedupe)}${option('kept', '保留', f.dedupe)}${option('capped', '配额剔除', f.dedupe)}${option('dup', '重复', f.dedupe)}
      </select></div>
      <div class="tt-field"><label>封面</label><select id="f-cover">
        ${option('all', '全部', f.cover)}${option('ok', '有本地封面', f.cover)}${option('missing', '缺封面', f.cover)}
      </select></div>
      <div class="tt-field"><label>商品卡</label><select id="f-product">
        ${option('all', '全部', f.product)}${option('yes', '有商品', f.product)}${option('no', '未挂商品', f.product)}
      </select></div>
      <div class="tt-field"><label>类目</label><select id="f-category">
        ${option('', '全部类目', f.category)}${cats.map((c) => option(c.name, `${c.name}（${c.count}）`, f.category)).join('')}
      </select></div>
      <div class="tt-field"><label>快照批次</label><select id="f-snapshot">
        ${option('', '全部批次', selectedSnap || '')}${snaps.map((x) => option(x.id, `${snapRef(x)} · ${num(x.item_count)} 条`, selectedSnap || '')).join('')}
      </select></div>
      <div class="tt-field"><label>排序</label><select id="f-sort">
        ${option('plays', '播放最多', f.sort)}${option('likes', '点赞最多', f.sort)}${option('comments', '评论最多', f.sort)}${option('interaction_rate', '互动率最高', f.sort)}${option('pub_time', '发布时间', f.sort)}${option('collected_at', '采集时间', f.sort)}
      </select></div>
      <div class="tt-field"><label>最低播放</label><input id="f-min-plays" type="number" min="0" step="1" value="${esc(f.min_plays)}" placeholder="不限"></div>
      <div class="tt-field"><label>最低点赞</label><input id="f-min-likes" type="number" min="0" step="1" value="${esc(f.min_likes)}" placeholder="不限"></div>
      <div class="tt-field"><label>方向</label><div class="tt-seg" id="f-order">
        <button type="button" data-order="desc" class="${f.order === 'desc' ? 'on' : ''}">从高到低</button>
        <button type="button" data-order="asc" class="${f.order === 'asc' ? 'on' : ''}">从低到高</button>
      </div></div>
    </div>
    <div class="tt-modal-actions">
      <button class="tt-btn ghost" type="button" id="filter-reset">重置</button>
      <button class="tt-btn primary" type="button" id="filter-apply">应用筛选</button>
    </div>`);
  let order = f.order;
  document.querySelectorAll('#f-order [data-order]').forEach((btn) => btn.addEventListener('click', () => {
    order = btn.dataset.order;
    document.querySelectorAll('#f-order [data-order]').forEach((b) => b.classList.toggle('on', b === btn));
  }));
  const syncOrderText = () => {
    const isDate = ['pub_time', 'collected_at'].includes($('f-sort').value);
    document.querySelectorAll('#f-order [data-order]').forEach((btn) => {
      btn.textContent = isDate
        ? (btn.dataset.order === 'desc' ? '最新在前' : '最旧在前')
        : (btn.dataset.order === 'desc' ? '从高到低' : '从低到高');
    });
  };
  $('f-sort').addEventListener('change', syncOrderText);
  syncOrderText();
  $('filter-reset').addEventListener('click', () => { closeModal(); resetFilters(false); });
  $('filter-apply').addEventListener('click', () => {
    state.filters = {
      ...state.filters,
      dedupe: $('f-dedupe').value,
      cover: $('f-cover').value,
      product: $('f-product').value,
      category: $('f-category').value,
      snapshot_id: $('f-snapshot').value ? Number($('f-snapshot').value) : null,
      sort: $('f-sort').value,
      order,
      min_plays: $('f-min-plays').value.trim(),
      min_likes: $('f-min-likes').value.trim(),
    };
    state.page = 1;
    closeModal();
    renderChips();
    loadItems();
  });
}

function openGroupModal() {
  openModal(`${modalHead('新建关键词组', '一个组最多 30 个关键词；单关键词目标 300 条。没有采集的轮次显示“待采”。')}
    <div class="tt-field"><label for="g-name">组名</label><input id="g-name" type="text" placeholder="如 storage box · 美区"></div>
    <div class="tt-field"><label for="g-keywords">关键词</label><textarea id="g-keywords" rows="3" placeholder="storage box, closet organizer"></textarea><div class="hint">逗号或换行分隔；英文关键词。</div></div>
    <div class="tt-field"><label for="g-target">单关键词目标</label><input id="g-target" type="number" min="20" max="300" value="300"></div>
    <div class="tt-modal-actions"><button class="tt-btn ghost" type="button" data-close-modal>取消</button><button class="tt-btn primary" id="group-go" type="button">创建组</button></div>`);
  $('group-go').addEventListener('click', async () => {
    const name = $('g-name').value.trim();
    const kws = $('g-keywords').value.split(/[\n,，]+/).map((k) => k.trim()).filter(Boolean);
    if (!name || !kws.length) { toast('组名和关键词都要填', 'bad'); return; }
    const btn = $('group-go');
    btn.disabled = true;
    btn.innerHTML = '<span class="tt-spinner"></span>创建中…';
    try {
      await api('/api/v1/ops/collect_group_save', { method: 'POST', body: {
        name, keywords: kws, target_per_keyword: Number($('g-target').value || 300),
      }});
      closeModal();
      toast(`已创建关键词组：${name}`, 'good');
      await loadGroups();
    } catch (err) {
      toast(`创建失败：${errText(err)}`, 'bad');
      btn.disabled = false;
      btn.textContent = '创建组';
    }
  });
}

/* ---------------- 动作 ---------------- */

async function runCoverBackfill(btn) {
  if (state.busy) return;
  state.busy = true;
  btn.disabled = true;
  const old = btn.textContent;
  btn.innerHTML = '<span class="tt-spinner"></span>重试封面…';
  try {
    const body = await api('/api/v1/m6/cover_backfill', { method: 'POST', body: { limit: 40 } });
    const d = body.data;
    toast(`尝试 ${d.attempted} 条：补回 ${d.ok}，失败 ${d.miss}，剩余 ${d.remaining}`, d.ok ? 'good' : 'bad');
    await Promise.all([loadStatus(), loadFacets(), loadItems(), loadSnapshots()]);
  } catch (err) {
    toast(`重试封面失败：${errText(err)}`, 'bad');
  } finally {
    state.busy = false;
    btn.disabled = false;
    btn.textContent = old;
  }
}

async function runDedupe(btn) {
  if (state.busy) return;
  const ok = await askConfirm(
    '重跑去重',
    '<p>会对当前工作区<b>全部已入库条目</b>重新计算：</p><ul><li>pHash 近重复（汉明距离 ≤ 8）</li><li>同作者同模板配额（最多 3 条）</li><li>回写 kept / dup / 配额剔除，并刷新案例与规律</li></ul><p class="tt-import-note">不会修改播放、点赞等原始指标；但会改变当前保留状态。真实库不是演练库，确认后才执行。</p>',
    '重跑去重'
  );
  if (!ok) return;
  state.busy = true;
  btn.disabled = true;
  const old = btn.textContent;
  btn.innerHTML = '<span class="tt-spinner"></span>去重中…';
  try {
    const body = await api('/api/v1/m6/dedupe_run', { method: 'POST', body: {} });
    const d = body.data;
    toast(`去重完成：保留 ${d.kept}，重复 ${d.dup}，配额剔除 ${d.capped}${d.degraded ? '（部分缺 pHash，按弱规则）' : ''}`, 'good');
    await Promise.all([loadStatus(), loadFacets(), loadItems(), loadGroups(), loadSnapshots()]);
  } catch (err) {
    toast(`去重失败：${errText(err)}`, 'bad');
  } finally {
    state.busy = false;
    btn.disabled = false;
    btn.textContent = old;
  }
}

function exportCsv() {
  const params = new URLSearchParams();
  if (state.q) params.set('q', state.q);
  const f = state.filters;
  for (const key of ['category', 'cover', 'product', 'dedupe', 'min_plays', 'min_likes', 'sort', 'order']) {
    if (f[key] !== '' && f[key] !== null && f[key] !== undefined && f[key] !== 'all') params.set(key, String(f[key]));
  }
  if (f.snapshot_id) params.set('snapshot_id', String(f.snapshot_id));
  toast('按当前筛选导出 CSV');
  window.location.href = `/api/v1/m6/video_export?${params}`;
}

/* ---------------- 事件 ---------------- */

function bindEvents() {
  document.querySelectorAll('.tt-tab').forEach((btn) => btn.addEventListener('click', () => switchTab(btn.dataset.tab)));
  document.querySelectorAll('#view-toggle [data-view]').forEach((btn) => btn.addEventListener('click', () => {
    state.view = btn.dataset.view;
    localStorage.setItem('tt_collect_view', state.view);
    document.querySelectorAll('#view-toggle [data-view]').forEach((b) => {
      b.classList.toggle('on', b === btn);
      b.setAttribute('aria-pressed', String(b === btn));
    });
    renderItems();
  }));

  const q = $('q');
  const applyQuery = () => {
    state.page = 1;
    if (state.tab === 'library') loadLibrary();
    else loadItems();
  };
  let timer = 0;
  q.addEventListener('input', () => {
    state.q = q.value.trim();
    state.page = 1;
    clearTimeout(timer);
    timer = setTimeout(applyQuery, 320);
  });
  q.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') { clearTimeout(timer); state.q = q.value.trim(); applyQuery(); }
    if (ev.key === 'Escape') { q.value = ''; state.q = ''; applyQuery(); }
  });

  $('btn-filter').addEventListener('click', openFilterModal);
  $('btn-export').addEventListener('click', exportCsv);
  $('btn-import').addEventListener('click', () => openImportModal());
  $('btn-import-2').addEventListener('click', () => openImportModal());
  $('btn-url').addEventListener('click', openUrlModal);
  $('btn-group-new').addEventListener('click', openGroupModal);
  $('btn-rescan').addEventListener('click', async () => { await loadSnapshots(); toast('已重新扫描 data/collect'); });
  $('btn-backfill').addEventListener('click', () => runCoverBackfill($('btn-backfill')));
  $('btn-dedupe').addEventListener('click', () => runDedupe($('btn-dedupe')));

  $('statline').addEventListener('click', (ev) => {
    const el = ev.target.closest('[data-stat]');
    if (!el) return;
    const kind = el.dataset.stat;
    if (kind === 'all') resetFilters(false);
    if (kind === 'kept') setFilter({ dedupe: 'kept' });
    if (kind === 'cover') setFilter({ cover: 'ok' });
    if (kind === 'missing') setFilter({ cover: 'missing' });
    if (kind === 'snapshots') switchTab('snapshots');
    if (kind === 'cases') location.href = '/pages/爆款视频库.html';
  });

  $('chips').addEventListener('click', (ev) => {
    const chip = ev.target.closest('[data-chip]');
    if (!chip) return;
    const raw = chip.dataset.chip;
    if (raw === 'reset') { resetFilters(true); return; }
    const [kind, value] = raw.split(':');
    if (kind === 'category') {
      const name = decodeURIComponent(value);
      setFilter({ category: state.filters.category === name ? '' : name });
    } else if (kind === 'snapshot') setFilter({ snapshot_id: '' });
    else if (kind === 'cover') setFilter({ cover: state.filters.cover === value ? 'all' : value });
    else if (kind === 'product') setFilter({ product: state.filters.product === value ? 'all' : value });
    else if (kind === 'dedupe') setFilter({ dedupe: state.filters.dedupe === value ? 'all' : value });
  });

  $('notice').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-goto="snapshots"]')) switchTab('snapshots');
  });

  $('items').addEventListener('click', (ev) => {
    const retry = ev.target.closest('[data-retry]');
    if (retry) {
      if (retry.dataset.retry === 'retry' || retry.dataset.retry === 'items') loadItems();
      if (retry.dataset.retry === 'reset') resetFilters(true);
      if (retry.dataset.retry === 'import') openImportModal();
      return;
    }
    const link = ev.target.closest('a');
    if (link) return;
    const card = ev.target.closest('[data-id]');
    if (card) openDrawer(Number(card.dataset.id));
  });
  $('items').addEventListener('keydown', (ev) => {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    const target = ev.target.closest('.tt-card[data-id], tr[data-id]');
    if (target) { ev.preventDefault(); openDrawer(Number(target.dataset.id)); }
  });
  $('pager').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-page]');
    if (!btn || btn.disabled) return;
    state.page = Math.max(1, Number(btn.dataset.page));
    loadItems();
  });

  $('lib-grid').addEventListener('click', (ev) => {
    const tile = ev.target.closest('[data-lib-id]');
    if (tile) openLibViewer(Number(tile.dataset.libId));
  });
  $('lib-grid').addEventListener('error', (ev) => {
    if (!(ev.target instanceof HTMLImageElement)) return;
    ev.target.insertAdjacentHTML('afterend', libMissingHtml());
    ev.target.remove();
  }, true);
  $('lib-empty').addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-lib-action]');
    if (!btn) return;
    if (btn.dataset.libAction === 'clear') {
      state.q = '';
      $('q').value = '';
      loadLibrary();
    } else {
      switchTab('items');
    }
  });
  $('lib-viewer').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-lib-close]') || ev.target.closest('#lib-btn-close')) closeLibViewer();
  });
  $('lib-viewer-stage').addEventListener('error', (ev) => {
    if (!(ev.target instanceof HTMLImageElement)) return;
    ev.target.insertAdjacentHTML('afterend', libMissingHtml('采集时没下载到封面，按实留白'));
    ev.target.remove();
  }, true);
  $('lib-btn-prev').addEventListener('click', () => libStep(-1));
  $('lib-btn-next').addEventListener('click', () => libStep(1));

  $('drawer-root').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-close-drawer]')) { closeDrawer(); return; }
    const copy = ev.target.closest('[data-copy]');
    if (copy) {
      const text = copy.dataset.copy || '';
      if (!text) { toast('没有可复制的链接', 'bad'); return; }
      navigator.clipboard?.writeText(text).then(() => toast('已复制', 'good')).catch(() => toast('复制失败，请手动选择', 'bad'));
    }
  });

  $('groups').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-group-new]')) { openGroupModal(); return; }
    const row = ev.target.closest('[data-round-snap]');
    if (row) { setFilter({ snapshot_id: Number(row.dataset.roundSnap) }); switchTab('items'); }
  });
  $('snapshots').addEventListener('click', (ev) => {
    if (ev.target.closest('[data-rescan]')) { loadSnapshots(); return; }
    const imp = ev.target.closest('[data-import]');
    if (imp) { openImportModal(imp.dataset.import); return; }
    const view = ev.target.closest('[data-view-snap]');
    if (view && view.dataset.viewSnap) { setFilter({ snapshot_id: Number(view.dataset.viewSnap) }); switchTab('items'); }
  });

  $('modal-root').addEventListener('click', (ev) => {
    if (ev.target.matches('[data-modal-overlay]') || ev.target.closest('[data-close-modal]')) closeModal();
  });

  window.addEventListener('resize', () => {
    updateChipsFade();
    updateTableHint();
  }, { passive: true });

  document.addEventListener('keydown', (ev) => {
    if (!$('lib-viewer').hidden) {
      if (ev.key === 'Escape') { closeLibViewer(); return; }
      if (ev.key === 'ArrowLeft') { libStep(-1); return; }
      if (ev.key === 'ArrowRight') { libStep(1); return; }
    }
    if (ev.key === 'Escape') {
      if ($('modal-root').innerHTML) { closeModal(); return; }
      if ($('drawer-root').innerHTML) { closeDrawer(); return; }
      if (document.activeElement === q && q.value) { q.value = ''; state.q = ''; loadItems(); }
      return;
    }
    if (ev.key === 'Tab') {
      const container = $('modal-root').querySelector('.tt-modal') || $('drawer-root').querySelector('.tt-drawer');
      if (!container) return;
      const focusables = Array.from(container.querySelectorAll('a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'))
        .filter((el) => el.getClientRects().length > 0 || el === document.activeElement);
      if (!focusables.length) { ev.preventDefault(); return; }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (!container.contains(document.activeElement)) {
        ev.preventDefault();
        first.focus();
      } else if (ev.shiftKey && document.activeElement === first) {
        ev.preventDefault();
        last.focus();
      } else if (!ev.shiftKey && document.activeElement === last) {
        ev.preventDefault();
        first.focus();
      }
      return;
    }
    if (ev.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName)) {
      if ($('modal-root').innerHTML || $('drawer-root').innerHTML || !$('lib-viewer').hidden) return;
      ev.preventDefault();
      q.focus();
    }
  });
}

async function init() {
  document.querySelectorAll('#view-toggle [data-view]').forEach((btn) => {
    const on = btn.dataset.view === state.view;
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', String(on));
  });
  if (state.view !== 'cards') renderItems();
  bindEvents();
  await Promise.allSettled([loadStatus(), loadFacets(), loadItems()]);
  loadGroups();
  loadSnapshots();

  const hash = location.hash;
  if (hash === '#library' || /^#item-\d+$/.test(hash)) {
    const deepId = (hash.match(/^#item-(\d+)$/) || [])[1];
    if (deepId) state.pendingLibId = Number(deepId);
    switchTab('library');
  }
}

init();
