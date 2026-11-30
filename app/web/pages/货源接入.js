import '/nav.js';
import { api, toast, fmtTime, escapeHtml } from '/app.js';

const $ = (id) => document.getElementById(id);

const ALLOWED_FILTERS = {
  shipIn48Hours: '48小时发货',
  freeExchange7days: '7天包换',
  powerMerchant: '实力商家',
  crossPotential: '跨境潜力',
  ttpft: '批发团',
  jxhy: '精选货源',
  isOnePsale: '一件代发',
};

const STATUS = {
  candidate: ['待比较', 'candidate'],
  shortlisted: ['备选', 'candidate'],
  picked: ['重点看', 'picked'],
  rejected: ['不采用', 'rejected'],
  imported: ['已建档', 'imported'],
};

const EXAMPLES = ['折叠椅', '收纳盒', '厨房置物架'];
const QUERY = new URLSearchParams(location.search);
const INITIAL_TAB = QUERY.get('tab');
const INITIAL_QUERY = QUERY.get('q');
const INITIAL_SCENE = QUERY.get('scene');
const INITIAL_OP = QUERY.get('op');

const state = {
  tab: 'live',
  keyword: '',
  page: 1,
  size: 24,
  live: { items: [], total: 0, has_more: false, stats: null, fetched_at: null, configured: null, note: '', api: '' },
  pool: { all: [], page: 1 },
  api: { caps: null, q: '', kind: 'all', current: null, scene: 'supplier', result: null },
  stats: null,
  connector: null,
  selected: new Set(),
  current: null,
  loading: false,
  searchDone: false,
  filters: {
    live: { priceMin: '', priceMax: '', categoryIds: '', services: [] },
    pool: { status: '', category: '' },
  },
};
if (['live', 'pool', 'favorites', 'api'].includes(INITIAL_TAB)) state.tab = INITIAL_TAB;

function imageUrl(path) {
  return `/api/v1/ops/local_image?path=${encodeURIComponent(path)}`;
}
function imagesOf(o) {
  const main = Array.isArray(o.main_images_json) ? o.main_images_json : [];
  const all = Array.isArray(o.images) ? o.images : [];
  return (main.length ? main : all).filter((img) => img && (img.path || img.url));
}
function imgSrcOf(img) {
  if (!img) return '';
  return img.path ? imageUrl(img.path) : (img.url || '');
}
function priceText(o) {
  const min = o.price_min ?? o.priceMin;
  const max = o.price_max ?? o.priceMax;
  if (min == null) return '<span class="pending">待补</span>';
  if (max && Number(max) !== Number(min)) return `<span class="p"><small>¥</small>${escapeHtml(min)}</span><span class="moq">– ¥${escapeHtml(max)}</span>`;
  return `<span class="p"><small>¥</small>${escapeHtml(min)}</span>`;
}
function statusChip(status) {
  const [label, kind] = STATUS[status] || [status || '—', 'candidate'];
  return `<span class="status-chip ${kind}">${escapeHtml(label)}</span>`;
}
function pending(value, unit = '') {
  if (value === null || value === undefined || value === '' || value === '[]' || value === '{}') {
    return '<span class="pending">待补</span>';
  }
  return `${escapeHtml(value)}${unit ? ` ${escapeHtml(unit)}` : ''}`;
}
function kv(k, v, unit = '') {
  return `<div class="k">${escapeHtml(k)}</div><div class="v">${pending(v, unit)}</div>`;
}
function tagHtml(tags, kind = '') {
  if (!tags || !tags.length) return '<span class="muted">标签待补</span>';
  return tags.slice(0, 4).map((tag) => `<span class="${kind}">${escapeHtml(tag)}</span>`).join('');
}
function liveBadge(item) {
  const badges = [];
  if (item.ship_48h) badges.push('<span class="green">48h发货</span>');
  if (item.is_one_psale) badges.push('<span class="green">一件代发</span>');
  if (item.is_free_postage) badges.push('<span class="green">包邮</span>');
  if (!badges.length) badges.push('<span class="gray">详情待补</span>');
  return badges.slice(0, 3).join('');
}

// ---------------------------------------------------------------- 框架数据

async function loadFrame() {
  const [offers, stats, connectors] = await Promise.all([
    api('/api/v1/m1/offers?limit=500'),
    api('/api/v1/ops/sourcing_stats'),
    api('/api/v1/ops/connectors'),
  ]);
  state.pool.all = offers.data.rows || [];
  state.stats = stats.data || {};
  state.connector = connectors.data.ali1688 || stats.data.connector || {};
  if (state.live.configured === null) state.live.configured = !!state.connector.configured;
  render();
}

function renderConnector() {
  const on = !!state.connector?.configured;
  const pill = $('btn-connector');
  if (!pill) return;
  pill.classList.toggle('ok', on);
  $('api-pill-text').textContent = on ? '1688 已连接' : '连接 1688';
  pill.title = on ? '1688 已连接，点击查看或更换账号' : '1688 还没连接，点击去连接';
}

const TAB_PURPOSE = {
  live: ['找货源', '搜 1688 真实商品，挑出想继续看的款'],
  pool: ['候选池', '把想继续看的商品放在一起，比较后决定建档或不采用'],
  favorites: ['收藏同步', '点一下，从本机已登录的 1688 收藏页同步商品；首次需要登录一次'],
  api: ['采购操作台', '找供应商、看商品、查订单、看物流、退款售后、换供应商，一步步办'],
};

function renderTabs() {
  document.querySelectorAll('[data-tab]').forEach((btn) => btn.classList.toggle('on', btn.dataset.tab === state.tab));
  $('pool-count').textContent = state.pool.all.length || 0;
  const purpose = $('tab-purpose');
  if (purpose) {
    const [name, text] = TAB_PURPOSE[state.tab] || TAB_PURPOSE.live;
    purpose.innerHTML = `<span>这里能做什么</span><p><strong>${escapeHtml(name)}</strong> ${escapeHtml(text)}</p>`;
  }
  renderSearchMode();
}

function renderSearchMode() {
  const input = $('q');
  const button = $('btn-search');
  if (!input || !button) return;
  if (state.tab === 'pool') {
    input.placeholder = '在候选池里搜商品或供应商';
    button.textContent = '筛选';
    button.setAttribute('aria-label', '筛选候选池');
    return;
  }
  input.placeholder = '输入商品词，比如：折叠椅 / 收纳盒';
  if (state.tab === 'favorites' || state.tab === 'api') {
    button.textContent = '去搜货源';
    button.setAttribute('aria-label', '去找货源搜商品');
  } else {
    button.textContent = '搜索';
    button.setAttribute('aria-label', '搜索 1688 货源');
  }
}

function hasActiveFilters() {
  const f = state.filters[state.tab];
  if (!f) return false;
  if (state.tab === 'live') return !!(f.priceMin || f.priceMax || f.categoryIds || f.services.length);
  return !!(f.status || f.category);
}

function activeFilterCount() {
  const f = state.filters[state.tab];
  if (!f) return 0;
  if (state.tab === 'live') {
    let n = 0;
    if (f.priceMin || f.priceMax) n += 1;
    if (f.categoryIds) n += 1;
    n += f.services.length;
    return n;
  }
  return (f.status ? 1 : 0) + (f.category ? 1 : 0);
}

function renderToolbar() {
  const rows = state.tab === 'live'
    ? state.live.items.length
    : (state.tab === 'pool' ? poolFiltered().length : 0);
  const show = rows > 0;
  $('toolbar').hidden = !show || state.loading;
  $('active-filters').hidden = !show || state.loading || !hasActiveFilters();
  if (!show) return;
  $('scope').innerHTML = scopeText();
  const count = activeFilterCount();
  $('filter-count').textContent = count ? ` ${count}` : '';
  const note = state.tab === 'live'
    ? (state.live.configured ? '只搜索，不会改你的 1688 账号' : '还没连接 1688，不会显示假商品')
    : '这里只保存你主动加入的商品';
  $('api-note').textContent = note;
  $('api-note').classList.toggle('warn', state.tab === 'live' && !state.live.configured);
}

function scopeText() {
  if (state.tab === 'live') {
    if (!state.keyword) return '1688 实时选品';
    const n = state.live.items.length;
    const total = state.live.total || n;
    return `<strong>“${escapeHtml(state.keyword)}”</strong> · 本页 ${n} 条${total ? ` · 共约 ${total} 条` : ''}`;
  }
  const count = poolFiltered().length;
  return `候选池 · <strong>${count}</strong> 条${hasActiveFilters() ? '（已筛选）' : ''}`;
}

function renderFilterChips() {
  const box = $('active-filters');
  if (!box) return;
  if (!hasActiveFilters()) {
    box.innerHTML = '';
    return;
  }
  const chips = [];
  const f = state.filters[state.tab];
  if (state.tab === 'live') {
    if (f.priceMin || f.priceMax) {
      const label = f.priceMin && f.priceMax ? `¥${f.priceMin}–¥${f.priceMax}` : (f.priceMin ? `¥${f.priceMin} 起` : `≤ ¥${f.priceMax}`);
      chips.push(`<button type="button" data-clear-filter="price">${escapeHtml(label)} ×</button>`);
    }
    if (f.categoryIds) chips.push(`<button type="button" data-clear-filter="categoryIds">类目 ${escapeHtml(f.categoryIds)} ×</button>`);
    f.services.forEach((key) => {
      chips.push(`<button type="button" data-clear-filter="service" data-key="${escapeHtml(key)}">${escapeHtml(ALLOWED_FILTERS[key] || key)} ×</button>`);
    });
  } else {
    if (f.status) chips.push(`<button type="button" data-clear-filter="status">${escapeHtml(STATUS[f.status]?.[0] || f.status)} ×</button>`);
    if (f.category) chips.push(`<button type="button" data-clear-filter="category">${escapeHtml(f.category)} ×</button>`);
  }
  chips.push('<button type="button" class="all" data-clear-filter="all">清除全部</button>');
  box.innerHTML = chips.join('');
  box.querySelectorAll('[data-clear-filter]').forEach((btn) => {
    btn.addEventListener('click', () => clearFilter(btn.dataset.clearFilter, btn.dataset.key));
  });
}

function clearFilter(kind, key = '') {
  const f = state.filters[state.tab];
  if (kind === 'all') {
    if (state.tab === 'live') {
      f.priceMin = ''; f.priceMax = ''; f.categoryIds = ''; f.services = [];
    } else {
      f.status = ''; f.category = '';
    }
  } else if (kind === 'price') {
    f.priceMin = ''; f.priceMax = '';
  } else if (kind === 'service') {
    f.services = f.services.filter((item) => item !== key);
  } else if (kind === 'categoryIds') {
    f.categoryIds = '';
  } else if (kind === 'status') {
    f.status = '';
  } else if (kind === 'category') {
    f.category = '';
  }
  if (state.tab === 'live' && state.keyword) runSearch(1);
  else { state.pool.page = 1; render(); }
}

// ---------------------------------------------------------------- 引导

function guideCard({ title, sub, activeStep = 1, doneSteps = [], actions = '', chips = '', note = '' }) {
  const steps = [
    { n: 1, title: '连接 1688 账号', text: '连接一次，后面直接搜货' },
    { n: 2, title: '搜真实货源', text: '看价格、起订量和供应商' },
    { n: 3, title: '加入候选池', text: '看中后勾选，统一保存' },
  ];
  return `<section class="a1688-guide">
    <div class="a1688-guide-copy">
      <span class="a1688-eyebrow">从这里开始 · 三步</span>
      <h2>${controlText(title)}</h2>
      <p>${controlText(sub)}</p>
      ${actions ? `<div class="a1688-guide-actions">${actions}</div>` : ''}
      ${chips ? `<div class="a1688-guide-chips">${chips}</div>` : ''}
      ${note ? `<div class="a1688-guide-note">${controlText(note)}</div>` : ''}
    </div>
    <div class="a1688-guide-steps">
      ${steps.map((step) => {
        const done = doneSteps.includes(step.n);
        return `<div class="a1688-guide-step ${step.n === activeStep ? 'on' : ''} ${done ? 'done' : ''}">
          <span class="n">${done ? '✓' : step.n}</span>
          <span class="copy"><strong>${controlText(step.title)}</strong><small>${controlText(step.text)}</small></span>
        </div>`;
      }).join('')}
    </div>
  </section>`;
}

function controlText(text) {
  return escapeHtml(text || '');
}

function renderGuide() {
  const slot = $('guide');
  if (!slot) return;
  if (state.loading) { slot.innerHTML = ''; return; }
  const poolRows = poolFiltered();
  const noLiveRows = state.tab === 'live' && !state.live.items.length;
  const noPoolRows = state.tab === 'pool' && !poolRows.length;

  if (state.tab === 'live' && !state.connector?.configured) {
    slot.innerHTML = guideCard({
      title: '先连接 1688，再开始选品',
      sub: '连接后才能搜真实商品。没连接时，页面不会用假数据充数。',
      activeStep: 1,
      actions: '<button class="a1688-solid-btn" data-guide-action="connect" type="button">连接 1688</button><a class="a1688-guide-link" href="https://www.1688.com/" target="_blank" rel="noopener">打开 1688 官网 ↗</a>',
      note: '凭证只保存在本机，不会显示在页面或日志里。',
    });
    bindGuideActions();
    return;
  }

  if (state.tab === 'live' && !state.keyword) {
    slot.innerHTML = guideCard({
      title: '输入商品词，先看 1688 真实货源',
      sub: '搜到的价格、起订量、供应商都来自 1688；看中后勾选，统一加入候选池。',
      activeStep: 2,
      doneSteps: [1],
      actions: '<button class="a1688-solid-btn" data-guide-action="focus" type="button">去搜索框</button>',
      chips: `<span class="label">示例关键词</span>${EXAMPLES.map((word) => `<button type="button" data-kw="${escapeHtml(word)}">${escapeHtml(word)}</button>`).join('')}`,
    });
    bindGuideActions();
    return;
  }

  if (state.tab === 'live' && noLiveRows && state.keyword) {
    slot.innerHTML = guideCard({
      title: '这次没找到匹配货源',
      sub: state.live.note || '换个商品词，或放宽价格、类目和服务筛选再试。',
      activeStep: 2,
      doneSteps: [1],
      actions: `${hasActiveFilters() ? '<button class="a1688-solid-btn" data-guide-action="clear" type="button">清空筛选</button>' : ''}<button class="a1688-ghost-btn" data-guide-action="focus" type="button">换个关键词</button>`,
    });
    bindGuideActions();
    return;
  }

  if (state.tab === 'pool' && noPoolRows) {
    const hasAny = state.pool.all.length > 0;
    const connected = !!state.connector?.configured;
    const step = connected ? (state.searchDone ? 3 : 2) : 1;
    slot.innerHTML = guideCard({
      title: hasAny ? '没有符合筛选的候选' : '还没有候选货源',
      sub: hasAny ? '清空筛选条件，或换个状态再看。' : '先去「找货源」搜商品，勾选想继续看的，再点「加入候选池」。这里只保存你主动选的商品。',
      activeStep: step,
      doneSteps: [...(connected ? [1] : []), ...(connected && state.searchDone ? [2] : [])],
      actions: hasAny
        ? '<button class="a1688-solid-btn" data-guide-action="clear" type="button">清空筛选</button>'
        : '<button class="a1688-solid-btn" data-guide-action="live" type="button">去找货源</button>',
    });
    bindGuideActions();
    return;
  }
  slot.innerHTML = '';
}

function bindGuideActions() {
  document.querySelectorAll('[data-guide-action]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const action = btn.dataset.guideAction;
      if (action === 'connect') openConnectorModal();
      if (action === 'focus' || action === 'live') { state.tab = 'live'; render(); $('q').focus(); }
      if (action === 'clear') clearFilter('all');
    });
  });
  document.querySelectorAll('[data-kw]').forEach((btn) => {
    btn.addEventListener('click', () => { $('q').value = btn.dataset.kw; runSearch(1); });
  });
}

// ---------------------------------------------------------------- 搜索

async function runSearch(page = 1) {
  const keyword = $('q').value.trim();
  if (!keyword) {
    toast('先输入关键词，再去 1688 搜', 'bad');
    $('q').focus();
    return;
  }
  state.keyword = keyword;
  state.page = Math.max(1, page);
  state.tab = 'live';
  state.selected.clear();
  state.loading = true;
  render();
  if (!state.connector?.configured) {
    state.loading = false;
    state.live = { ...state.live, configured: false, items: [], total: 0, note: '还没连接 1688 账号。' };
    render();
    openConnectorModal();
    return;
  }
  const f = state.filters.live;
  const params = new URLSearchParams({ q: state.keyword, page: String(state.page), size: String(state.size) });
  if (f.priceMin) params.set('price_min', f.priceMin);
  if (f.priceMax) params.set('price_max', f.priceMax);
  if (f.categoryIds) params.set('category_ids', f.categoryIds);
  if (f.services.length) params.set('filters', f.services.join(','));
  try {
    const res = await api(`/api/v1/ops/offer_search?${params.toString()}`);
    state.live = { ...res.data, configured: !!res.data.configured };
    state.loading = false;
    state.searchDone = true;
    render();
    if (!res.data.configured) openConnectorModal();
  } catch (err) {
    state.loading = false;
    state.live = { ...state.live, items: [], total: 0, note: err.message || '搜索失败' };
    render();
    toast(err.message || '搜索失败', 'bad');
  }
}

// ---------------------------------------------------------------- 列表

function poolFiltered() {
  let rows = state.pool.all.slice();
  const q = ($('q').value || '').trim().toLowerCase();
  if (q) rows = rows.filter((o) => [o.title, o.offer_id, o.supplier_name].filter(Boolean).join(' ').toLowerCase().includes(q));
  const f = state.filters.pool;
  if (f.category) rows = rows.filter((o) => String(o.category_path || '未分类').split('>')[0].trim() === f.category);
  if (f.status) rows = rows.filter((o) => o.status === f.status);
  return sortRows(rows);
}

function liveRows() {
  return sortRows(state.live.items.slice());
}

function sortRows(rows) {
  const sort = $('sort').value;
  const arr = rows.slice();
  if (sort === 'price_asc') arr.sort((a, b) => Number(a.price_min ?? 9e9) - Number(b.price_min ?? 9e9));
  else if (sort === 'price_desc') arr.sort((a, b) => Number(b.price_min ?? -1) - Number(a.price_min ?? -1));
  else if (sort === 'moq_asc') arr.sort((a, b) => Number(a.moq ?? 9e9) - Number(b.moq ?? 9e9));
  else if (sort === 'rating_desc') arr.sort((a, b) => Number(b.rating ?? b.supplier?.rating ?? -1) - Number(a.rating ?? a.supplier?.rating ?? -1));
  else if (sort === 'recent') arr.sort((a, b) => String(b.collected_at || b.fetched_at || '').localeCompare(String(a.collected_at || a.fetched_at || '')));
  return arr;
}

function syncSortLinks() {
  const current = $('sort').value;
  document.querySelectorAll('[data-sortval]').forEach((btn) => {
    const val = btn.dataset.sortval;
    const on = val === current || (val === 'price_asc' && current === 'price_desc');
    btn.classList.toggle('on', on);
    if (btn.dataset.priceSort) btn.querySelector('.arrow').textContent = current === 'price_desc' ? '↓' : '↑';
  });
}

function render() {
  renderTabs();
  renderConnector();
  syncSortLinks();
  renderToolbar();
  renderFilterChips();
  renderGuide();
  renderGrid();
  renderPager();
  if (state.tab === 'api' && state.api.caps) renderApiPane();
  renderBulk();
}

function renderGrid() {
  const grid = $('grid');
  const favPane = $('favorites-pane');
  const apiPane = $('api-pane');
  if (favPane) favPane.hidden = state.tab !== 'favorites';
  if (apiPane) apiPane.hidden = state.tab !== 'api';
  if (state.tab === 'favorites' || state.tab === 'api') {
    grid.innerHTML = '';
    return;
  }
  if (state.loading) {
    grid.innerHTML = `<div class="a1688-loading">${Array.from({ length: 8 }).map(() => '<div class="sk"></div>').join('')}</div>`;
    return;
  }
  let rows = [];
  if (state.tab === 'live') rows = liveRows();
  else {
    const all = poolFiltered();
    const pages = Math.max(1, Math.ceil(all.length / state.size));
    if (state.pool.page > pages) state.pool.page = pages;
    rows = all.slice((state.pool.page - 1) * state.size, state.pool.page * state.size);
  }
  if (!rows.length) {
    grid.innerHTML = '';
    return;
  }
  const hint = state.tab === 'live'
    ? '点卡片看详情；看中后勾选，再用底部按钮一起加入候选池。'
    : '点卡片看详情；决定继续就「建档」，不合适就「不采用」。';
  grid.innerHTML = `<div class="a1688-result-hint">${hint}</div>
    <div class="a1688-grid">${rows.map((item) => state.tab === 'live' ? liveCard(item) : poolCard(item)).join('')}</div>`;
  bindCardActions();
}

function itemKey(item) {
  return String(item.offer_id || item.open_offer_id || '');
}
function canPool(item) {
  return !!String(item.offer_id || '').trim();
}

function liveCard(item) {
  const key = itemKey(item);
  const selected = state.selected.has(key);
  const img = item.image
    ? `<img src="${escapeHtml(item.image)}" referrerpolicy="no-referrer" loading="lazy" alt="" />`
    : '<div class="noimg">1688 没有返回主图</div>';
  const supplier = item.supplier_name || '供应商待补';
  const loc = item.ship_from || '发货地待补';
  const moq = item.moq != null ? `${item.moq}${escapeHtml(item.unit || '件')}起批` : '起订量待补';
  return `<article class="a1688-card ${selected ? 'sel' : ''}" data-card-live="${escapeHtml(key)}" tabindex="0" role="button">
    <div class="a1688-card-media">
      ${img}
      <div class="a1688-card-badges">${liveBadge(item)}</div>
      ${canPool(item) ? `<label class="a1688-card-check" title="选择这条">
        <input type="checkbox" data-pick="${escapeHtml(key)}" ${selected ? 'checked' : ''} />
      </label>` : '<div class="a1688-card-status" title="这条缺少商品编号，先打开 1688 查看">暂不能加入</div>'}
    </div>
    <div class="a1688-card-body">
      <h3 class="a1688-card-title">${escapeHtml(item.title || '标题待补')}</h3>
      <div class="a1688-card-price">${priceText(item)}<span class="moq">${moq}</span></div>
      <div class="a1688-card-tags">${tagHtml(item.tags || [], '')}</div>
      <div class="a1688-card-supplier">
        <span class="name" title="${escapeHtml(supplier)}">${escapeHtml(supplier)}</span>
        <span class="loc">${escapeHtml(loc)}</span>
        ${item.rating != null ? `<span class="rate">★ ${escapeHtml(item.rating)}</span>` : ''}
      </div>
    </div>
  </article>`;
}

function poolCard(o) {
  const imgs = imagesOf(o);
  const img = imgs[0] ? `<img src="${escapeHtml(imgSrcOf(imgs[0]))}" loading="eager" referrerpolicy="no-referrer" alt="" />` : '<div class="noimg">无主图</div>';
  const [label, kind] = STATUS[o.status] || [o.status || '候选', 'candidate'];
  const missing = Array.isArray(o.missing) ? o.missing : [];
  const supplier = o.supplier_name || '供应商待补';
  const moq = o.moq != null ? `${o.moq} 件起` : '起订待补';
  const tags = [];
  if (o.ship_48h) tags.push('48h发货');
  if (o.dropship) tags.push('一件代发');
  if (!tags.length) tags.push(missing.length ? `还差 ${missing.length} 项资料` : '资料齐全');
  return `<article class="a1688-card" data-card-pool="${escapeHtml(o.offer_id)}" tabindex="0" role="button">
    <div class="a1688-card-media">
      ${img}
      <div class="a1688-card-badges">
        <span class="${kind === 'imported' ? 'gray' : (kind === 'rejected' ? 'gray' : '')}">${escapeHtml(label)}</span>
        ${o.is_test ? '<span class="gray">样例</span>' : ''}
      </div>
      <div class="a1688-card-status">商品编号 ${escapeHtml(o.offer_id)}</div>
    </div>
    <div class="a1688-card-body">
      <h3 class="a1688-card-title">${escapeHtml(o.title || '未命名候选')}</h3>
      <div class="a1688-card-price">${priceText(o)}<span class="moq">${escapeHtml(moq)}</span></div>
      <div class="a1688-card-tags">${tagHtml(tags, missing.length ? '' : 'green')}</div>
      <div class="a1688-card-supplier">
        <span class="name" title="${escapeHtml(supplier)}">${escapeHtml(supplier)}</span>
        <span class="loc">${escapeHtml(o.ship_from || '发货地待补')}</span>
        ${o.supplier_rating != null ? `<span class="rate">★ ${escapeHtml(o.supplier_rating)}</span>` : ''}
      </div>
    </div>
  </article>`;
}

function bindCardActions() {
  document.querySelectorAll('[data-card-live]').forEach((card) => {
    const open = () => {
      const item = state.live.items.find((row) => itemKey(row) === card.dataset.cardLive);
      if (item) openLive(item);
    };
    card.addEventListener('click', (ev) => { if (!ev.target.closest('[data-pick]')) open(); });
    card.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } });
  });
  document.querySelectorAll('[data-card-pool]').forEach((card) => {
    const open = () => {
      const stub = state.pool.all.find((row) => String(row.offer_id) === card.dataset.cardPool);
      if (stub) openPool(stub.offer_id);
    };
    card.addEventListener('click', open);
    card.addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(); } });
  });
  document.querySelectorAll('[data-pick]').forEach((el) => {
    el.addEventListener('click', (ev) => ev.stopPropagation());
    el.addEventListener('change', () => {
      const id = el.dataset.pick;
      if (el.checked) state.selected.add(id); else state.selected.delete(id);
      el.closest('.a1688-card')?.classList.toggle('sel', el.checked);
      renderBulk();
    });
  });
}

function renderPager() {
  const old = document.querySelector('.a1688-pager');
  if (old) old.remove();
  if (state.loading) return;
  if (state.tab === 'favorites' || state.tab === 'api') return;
  if (state.tab === 'live') {
    if (!state.live.items.length) return;
    if (state.page <= 1 && !state.live.has_more) return;
    const pager = document.createElement('div');
    pager.className = 'a1688-pager';
    pager.innerHTML = `<button data-page="${state.page - 1}" ${state.page <= 1 ? 'disabled' : ''} type="button">上一页</button>
      <span>第 ${state.page} 页</span>
      <button data-page="${state.page + 1}" ${state.live.has_more ? '' : 'disabled'} type="button">下一页</button>`;
    $('grid').after(pager);
    pager.querySelectorAll('[data-page]').forEach((btn) => btn.addEventListener('click', () => runSearch(Number(btn.dataset.page))));
    return;
  }
  const total = poolFiltered().length;
  const pages = Math.max(1, Math.ceil(total / state.size));
  if (pages <= 1) return;
  const page = Math.min(state.pool.page, pages);
  const pager = document.createElement('div');
  pager.className = 'a1688-pager';
  pager.innerHTML = `<button data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''} type="button">上一页</button>
    <span>第 ${page} / ${pages} 页</span>
    <button data-page="${page + 1}" ${page >= pages ? 'disabled' : ''} type="button">下一页</button>`;
  $('grid').after(pager);
  pager.querySelectorAll('[data-page]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = Number(btn.dataset.page);
      if (target >= 1 && target <= pages) { state.pool.page = target; render(); }
    });
  });
}

function renderBulk() {
  const bar = $('bulkbar');
  const count = state.selected.size;
  bar.classList.toggle('on', state.tab === 'live' && count > 0);
  $('bulk-count').textContent = count;
  $('btn-bulk-add').textContent = count ? `加入候选池（${count} 件）` : '加入候选池';
  $('btn-bulk-add').disabled = count === 0;
}

// ---------------------------------------------------------------- 筛选弹窗

function openFilterModal() {
  const isPool = state.tab === 'pool';
  const f = isPool ? state.filters.pool : state.filters.live;
  const categories = Object.keys((state.stats || {}).by_category || {});
  const serviceBox = Object.entries(ALLOWED_FILTERS).map(([key, label]) => `
    <label class="a1688-filter-check"><input type="checkbox" data-f-service="${key}" ${f.services?.includes(key) ? 'checked' : ''} />${escapeHtml(label)}</label>`).join('');
  const liveFields = `
    <div class="a1688-filter-section">
      <label class="a1688-filter-label">价格区间</label>
      <div class="a1688-filter-price">
        <input id="f-price-min" type="number" min="0" step="0.01" placeholder="最低" value="${escapeHtml(f.priceMin || '')}" />
        <span>—</span>
        <input id="f-price-max" type="number" min="0" step="0.01" placeholder="最高" value="${escapeHtml(f.priceMax || '')}" />
        <em>元</em>
      </div>
    </div>
    <div class="a1688-filter-section">
      <label class="a1688-filter-label" for="f-category-ids">商品类目（可不填）</label>
      <input id="f-category-ids" class="a1688-filter-wide" type="text" placeholder="不知道就留空；知道编号再填，多个用逗号分隔" value="${escapeHtml(f.categoryIds || '')}" />
    </div>
    <div class="a1688-filter-section">
      <label class="a1688-filter-label">服务与货源</label>
      <div class="a1688-filter-checks">${serviceBox}</div>
    </div>`;
  const poolFields = `
    <div class="a1688-filter-section">
      <label class="a1688-filter-label" for="f-status">候选状态</label>
      <select id="f-status" class="a1688-filter-wide">
        <option value="">全部状态</option>
        ${Object.entries(STATUS).filter(([key]) => ['candidate', 'picked', 'rejected', 'imported'].includes(key)).map(([key, [label]]) => `<option value="${key}" ${f.status === key ? 'selected' : ''}>${label}</option>`).join('')}
      </select>
    </div>
    <div class="a1688-filter-section">
      <label class="a1688-filter-label" for="f-category">候选类目</label>
      <select id="f-category" class="a1688-filter-wide" ${categories.length ? '' : 'disabled'}>
        <option value="">${categories.length ? '全部类目' : '候选池暂无类目'}</option>
        ${categories.map((name) => `<option value="${escapeHtml(name)}" ${f.category === name ? 'selected' : ''}>${escapeHtml(name)}</option>`).join('')}
      </select>
    </div>`;
  $('modal-root').innerHTML = `<div class="a1688-modal-mask"><div class="a1688-modal a1688-filter-modal">
    <div class="a1688-modal-head"><h3>${isPool ? '筛选候选池' : '筛选 1688 货源'}</h3><button class="a1688-ghost-btn" data-close type="button">关闭</button></div>
    <div class="a1688-modal-body">${isPool ? poolFields : liveFields}</div>
    <div class="a1688-modal-foot">
      <button class="a1688-ghost-btn" id="filter-reset" type="button">重置</button>
      <button class="a1688-solid-btn" id="filter-apply" type="button">应用筛选</button>
    </div>
  </div></div>`;
  $('modal-root').querySelectorAll('[data-close]').forEach((btn) => btn.addEventListener('click', closeModal));
  $('modal-root').querySelector('.a1688-modal-mask').addEventListener('click', (ev) => { if (ev.target.classList.contains('a1688-modal-mask')) closeModal(); });
  $('filter-reset').addEventListener('click', () => {
    if (isPool) {
      state.filters.pool = { status: '', category: '' };
    } else {
      state.filters.live = { priceMin: '', priceMax: '', categoryIds: '', services: [] };
    }
    closeModal();
    if (!isPool && state.keyword) runSearch(1);
    else { state.pool.page = 1; render(); }
  });
  $('filter-apply').addEventListener('click', () => {
    if (isPool) {
      state.filters.pool = { status: $('f-status').value, category: $('f-category').value };
      state.pool.page = 1;
      closeModal();
      render();
    } else {
      state.filters.live = {
        priceMin: $('f-price-min').value.trim(),
        priceMax: $('f-price-max').value.trim(),
        categoryIds: $('f-category-ids').value.trim(),
        services: Array.from(document.querySelectorAll('[data-f-service]:checked')).map((el) => el.dataset.fService),
      };
      closeModal();
      if (state.keyword) runSearch(1);
      else render();
    }
  });
}

// ---------------------------------------------------------------- 收藏快照

let favSyncing = false;
let favLoginPolling = false;

async function loadFavoritesStatus() {
  const box = $('fav-status');
  if (!box) return;
  try {
    const res = await api('/api/v1/ops/favorites_status');
    const d = res.data || {};
    if (!d.available) {
      box.innerHTML = `<div class="meta">还没有同步记录。点「一键同步收藏」，系统会读取本机已登录的 1688 收藏页；首次使用需要登录一次。</div>`;
      const dl = $('fav-download');
      if (dl) dl.hidden = true;
      return;
    }
    const declared = d.declared_total == null ? '' : `<div><span class="k">1688 收藏夹</span><br><strong>${escapeHtml(String(d.declared_total))}</strong> 条</div>`;
    box.innerHTML = `
      <div><span class="k">上次同步</span><br><strong>${escapeHtml(String(d.count || 0))}</strong> 条</div>
      ${declared}
      <div><span class="k">同步时间</span><br><span class="meta">${escapeHtml(d.synced_at ? fmtTime(d.synced_at) : '时间待补')}</span></div>
      <div><span class="k">候选池现在</span><br><strong>${escapeHtml(String(d.current_pool_count ?? 0))}</strong> 条</div>
      ${d.invalid_count != null ? `<div><span class="k">其中已下架</span><br><span class="meta">${escapeHtml(String(d.invalid_count))} 条</span></div>` : ''}
      ${d.empty ? `<div class="a1688-fav-empty">当前 1688 收藏夹是空的；这次同步没有新增商品。</div>` : ''}
      ${Number(d.count || 0) > 0 && Number(d.current_pool_count ?? 0) === 0 ? `<div class="a1688-fav-empty">上次同步的 ${escapeHtml(String(d.count))} 条还在存档，候选池现在为空。点「一键同步收藏」再导入一次。</div>` : ''}
    `;
    const dl = $('fav-download');
    if (dl) dl.hidden = !d.download_url;
  } catch (err) {
    box.innerHTML = `<div class="meta">读取同步记录失败：${escapeHtml(err.message || '未知错误')}</div>`;
  }
}

function setFavBusy(busy, label = '正在同步…') {
  const btn = $('fav-sync-btn');
  if (!btn) return;
  btn.disabled = !!busy;
  btn.textContent = busy ? label : '一键同步收藏';
}

function setFavLoginBox(show, title = '需要登录 1688', message = '') {
  const box = $('fav-login-box');
  if (!box) return;
  box.hidden = !show;
  if ($('fav-login-title')) $('fav-login-title').textContent = title;
  if ($('fav-login-msg')) $('fav-login-msg').textContent = message;
}

async function startFavoritesLogin(auto = false) {
  if (favLoginPolling) return;
  favLoginPolling = true;
  setFavLoginBox(true, '需要登录 1688', '正在打开登录窗口…');
  try {
    const res = await api('/api/v1/ops/favorites_login', { method: 'POST', body: {} });
    const d = res.data || {};
    if (d.status === 'ready') {
      favLoginPolling = false;
      setFavLoginBox(false);
      if (auto) await syncFavorites();
      return;
    }
    setFavLoginBox(true, '需要登录 1688', '登录窗口已打开，请用 1688 或淘宝 App 扫码；完成后会自动继续同步。');
    const started = Date.now();
    while (Date.now() - started < 180000) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      const status = await api('/api/v1/ops/favorites_login_status');
      const s = status.data || {};
      if (s.status === 'ready') {
        favLoginPolling = false;
        setFavLoginBox(false);
        toast('1688 已登录，继续同步收藏');
        if (auto) await syncFavorites();
        return;
      }
      if (s.status === 'failed') {
        favLoginPolling = false;
        setFavLoginBox(true, '登录没有完成', s.message || '请重新打开登录窗口再扫码。');
        setFavBusy(false);
        return;
      }
    }
    favLoginPolling = false;
    setFavLoginBox(true, '登录等待超时', '请重新打开登录窗口再扫码。');
    setFavBusy(false);
  } catch (err) {
    favLoginPolling = false;
    setFavLoginBox(true, '登录窗口没有打开', err.message || '请重试。');
    setFavBusy(false);
  }
}

async function syncFavorites() {
  if (favSyncing) return;
  favSyncing = true;
  setFavBusy(true, '正在读取收藏页…');
  const result = $('fav-result');
  if (result) result.innerHTML = '<div class="a1688-note">正在读取 1688 收藏页；如果首次使用，会先打开登录窗口。</div>';
  try {
    const res = await api('/api/v1/ops/favorites_capture', { method: 'POST', body: {} });
    const d = res.data || {};
    const s = d.summary || {};
    if (d.empty || Number(d.count || 0) === 0) {
      if (result) result.innerHTML = `<div class="a1688-note">当前 1688 收藏夹没有商品；这次没有新增。候选池现有 ${escapeHtml(String(state.pool.all.length || 0))} 条。</div>`;
    } else {
      if (result) result.innerHTML = `<div class="a1688-note ok">已同步 ${escapeHtml(String(d.count || 0))} 条：新增 ${escapeHtml(String(s.created || 0))}、更新 ${escapeHtml(String(s.updated || 0))}、跳过 ${escapeHtml(String(s.skipped || 0))}。候选池已刷新。</div>`;
    }
    if (d.invalid_count) {
      if (result) result.innerHTML += `<div class="a1688-note">另有 ${escapeHtml(String(d.invalid_count))} 条失效商品，暂未导入。</div>`;
    }
    await loadFrame();
    await loadFavoritesStatus();
    toast(`收藏同步完成：${d.count || 0} 条`);
  } catch (err) {
    if (err.code === 'E_FAVORITES_LOGIN_REQUIRED') {
      favSyncing = false;
      setFavBusy(true, '等待登录…');
      if (result) result.innerHTML = '<div class="a1688-note">需要先登录 1688；登录窗口会自动打开。</div>';
      await startFavoritesLogin(true);
      return;
    }
    if (result) result.innerHTML = `<div class="a1688-note bad">${escapeHtml(err.message || '同步失败')}${err.hint ? `<br><span class="meta">${escapeHtml(err.hint)}</span>` : ''}</div>`;
    toast(err.message || '同步失败', 'bad');
  } finally {
    favSyncing = false;
    if (!favLoginPolling) setFavBusy(false);
  }
}

async function handleFavoritesFile(ev) {
  const file = ev.target.files && ev.target.files[0];
  if (!file) return;
  const result = $('fav-result');
  if (result) result.innerHTML = `<div class="a1688-note">正在读取文件 ${escapeHtml(file.name)}…</div>`;
  try {
    const parsed = JSON.parse(await file.text());
    const items = Array.isArray(parsed)
      ? parsed
      : (Array.isArray(parsed.items) ? parsed.items : (Array.isArray(parsed.offers) ? parsed.offers : null));
    if (!items || !items.length) throw new Error('这个文件里没有商品列表');
    const res = await api('/api/v1/ops/favorites_import', {
      method: 'POST',
      body: {
        items,
        source: `收藏导入文件 · ${file.name}`,
        source_url: 'https://purchase.1688.com/favorites/favorite_offer.htm',
      },
    });
    const d = res.data || {};
    const s = d.summary || {};
    if (result) {
      result.innerHTML = `<div class="a1688-note ok">已导入 ${escapeHtml(String(d.imported || 0))} 条：新增 ${escapeHtml(String(s.created || 0))}、更新 ${escapeHtml(String(s.updated || 0))}、跳过 ${escapeHtml(String(s.skipped || 0))}、格式不对 ${escapeHtml(String(d.rejected || 0))}。候选池已刷新。</div>`;
    }
    await loadFrame();
    await loadFavoritesStatus();
    toast(`收藏已导入：${d.imported || 0} 条`);
  } catch (err) {
    if (result) result.innerHTML = `<div class="a1688-note bad">${escapeHtml(err.message || '导入失败')}</div>`;
  } finally {
    ev.target.value = '';
  }
}

// ---------------------------------------------------------------- API 能力

async function loadCapabilities(force = false) {
  const groups = $('api-groups');
  if (!groups) return;
  if (state.api.caps && !force) {
    renderApiPane();
    return;
  }
  const sceneBox = $('wb-scene');
  if (sceneBox) sceneBox.innerHTML = '<div class="a1688-loading a1688-api-loading"><div class="sk"></div><div class="sk"></div><div class="sk"></div></div>';
  groups.innerHTML = '<div class="a1688-loading a1688-api-loading"><div class="sk"></div><div class="sk"></div><div class="sk"></div></div>';
  try {
    const res = await api('/api/v1/ops/ali1688_capabilities');
    state.api.caps = res.data || null;
    if (INITIAL_SCENE && (state.api.caps?.workbench || []).some((scene) => scene.id === INITIAL_SCENE)) {
      state.api.scene = INITIAL_SCENE;
    }
    renderApiPane();
    if (INITIAL_OP && wbSceneOf(INITIAL_OP)) openWorkbenchOp(INITIAL_OP);
  } catch (err) {
    groups.innerHTML = `<div class="a1688-note bad">采购功能读取失败：${escapeHtml(err.message || '未知错误')}</div>`;
    if (sceneBox) sceneBox.innerHTML = `<div class="a1688-note bad">读取失败：${escapeHtml(err.message || '未知错误')}</div>`;
  }
}

function apiRow(name) {
  const groups = state.api.caps?.groups || [];
  for (const group of groups) {
    const found = (group.items || []).find((row) => row.name === name);
    if (found) return found;
  }
  return null;
}

const WB_LABELS = {
  companyName: '公司', loginId: '登录名', userId: '用户 ID', relationDesc: '关系说明',
  domainInPlatforms: '店铺域名', productName: '商品名称', sellerName: '卖家', buyerName: '买家',
  orderStatus: '订单状态', payStatus: '支付状态', totalAmount: '订单金额',
  totalRecords: '总数', totalRecord: '总数', pageNum: '页码', pageSize: '每页',
  orderId: '订单号', sellerLoginId: '卖家', buyerLoginId: '买家', sumPayment: '应付',
  sumCarriage: '运费', status: '状态', gmtCreate: '创建时间', createTime: '创建时间',
  offerId: '商品编号', productId: '商品编号', title: '标题', subject: '标题',
  quantity: '数量', amount: '金额', price: '价格', companyNo: '公司编码',
  companyPhone: '电话', supportPrint: '支持打单', refundId: '退款单号',
  refundStatus: '退款状态', logisticsNo: '物流单号', logisticsCompany: '物流公司',
  time: '时间', desc: '说明', success: '成功', message: '提示', code: '错误码',
  tradeModeNameList: '交易方式', flowFlag: '下单方式', sumPaymentNoCarriage: '货款',
  orderPreviewResuslt: '订单预览', paymentAgreements: '代扣协议',
};

function wbSceneOf(apiName) {
  for (const scene of state.api.caps?.workbench || []) {
    for (const group of scene.groups || []) {
      const found = (group.ops || []).find((op) => op.api === apiName);
      if (found) return { scene, group, op: found };
    }
  }
  return null;
}

function wbOpOf(apiName) {
  return wbSceneOf(apiName)?.op || null;
}

function renderApiPane() {
  const caps = state.api.caps;
  if (!caps) return;
  const scenes = caps.workbench || [];
  if (!scenes.some((scene) => scene.id === state.api.scene)) state.api.scene = scenes[0]?.id || '';
  const acc = caps.account || {};
  const badge = $('api-account-badge');
  if (badge) {
    const role = String(acc.account_role || '').replace('采购服务商', '采购账号');
    badge.innerHTML = `<span class="a1688-wb-dot"></span><strong>${escapeHtml(acc.account_name || '账号待补')}</strong><span>${escapeHtml(acc.account_type || '')} · ${escapeHtml(role)}</span>`;
    badge.title = `AppKey ${acc.app_key || '待补'} · ${acc.app_name || ''} · 授权 ${acc.authorized_at || '待补'}`;
  }
  renderWbScenes(scenes);
  renderWbScene();
  renderDevDirectory(caps);
  renderWbResult();
}

function renderWbScenes(scenes) {
  const box = $('wb-scenes');
  if (!box) return;
  box.innerHTML = scenes.map((scene) => `
    <button type="button" role="tab" data-wb-scene="${escapeHtml(scene.id)}" class="${scene.id === state.api.scene ? 'on' : ''}">
      <span class="a1688-wb-scene-icon">${escapeHtml(scene.icon || '·')}</span>
      <span class="a1688-wb-scene-name">${escapeHtml(scene.name)}<small>${escapeHtml(String(scene.count || 0))} 件事</small></span>
    </button>`).join('');
}

function renderWbScene() {
  const box = $('wb-scene');
  if (!box) return;
  const scene = (state.api.caps?.workbench || []).find((item) => item.id === state.api.scene);
  if (!scene) {
    box.innerHTML = '<div class="a1688-note">还没有读到业务场景。</div>';
    return;
  }
  const groups = scene.groups || [];
  const jump = groups.length > 1 ? `<div class="a1688-wb-jump" role="group" aria-label="快速跳到分组">
    ${groups.map((group, index) => `<button type="button" data-wb-jump="wb-group-${index}">${escapeHtml(group.name)}<span>${escapeHtml(String((group.ops || []).length))}</span></button>`).join('')}
  </div>` : '';
  box.innerHTML = `
    <div class="a1688-wb-scene-head">
      <div>
        <span class="a1688-eyebrow">现在要办</span>
        <h3>${escapeHtml(scene.name)}</h3>
        <p>${escapeHtml(scene.intro || '')}</p>
      </div>
      <span class="a1688-wb-count">${escapeHtml(String(scene.count || 0))} 件事</span>
    </div>
    ${jump}
    ${groups.map((group, index) => `
      <section class="a1688-wb-group" id="wb-group-${index}">
        <div class="a1688-wb-group-head"><h4>${escapeHtml(group.name)}</h4><p>${escapeHtml(group.desc || '')}</p></div>
        <div class="a1688-wb-cards">
          ${(group.ops || []).map((op) => wbCard(op)).join('')}
        </div>
      </section>`).join('')}`;
}

function wbCard(op) {
  const isWrite = op.kind === 'write';
  const badges = [
    isWrite ? '<span class="a1688-wb-badge write">会改动</span>' : '<span class="a1688-wb-badge read">只查看</span>',
    op.requires_file ? '<span class="a1688-wb-badge file">要上传文件</span>' : '',
    ((op.fields || []).filter((field) => field.required || field.default === undefined).length)
      ? `<span class="a1688-wb-badge form" title="只算需要你确认的字段；页码、每页条数等带默认值的不计入">要填 ${escapeHtml(String((op.fields || []).filter((field) => field.required || field.default === undefined).length))} 项</span>`
      : '',
  ].join('');
  const footNote = isWrite ? (op.requires_file ? '需去 1688 上传' : '提交前确认') : '不会改账号';
  return `<article class="a1688-wb-card ${isWrite ? 'write' : ''}">
    <div class="a1688-wb-card-top">${badges}</div>
    <h5>${escapeHtml(op.label)}</h5>
    <p>${escapeHtml(op.brief || op.description || '')}</p>
    <div class="a1688-wb-card-foot">
      <button type="button" class="${isWrite ? 'a1688-ghost-btn' : 'a1688-solid-btn'}" data-wb-op="${escapeHtml(op.api)}">${escapeHtml(op.cta || (isWrite ? '填写并确认' : '打开查询'))}</button>
      <span>${footNote}</span>
    </div>
  </article>`;
}

function renderDevDirectory(caps) {
  const groups = $('api-groups');
  if (!groups) return;
  const acc = caps.account || {};
  const summary = caps.summary || {};
  $('api-account').innerHTML = `
    <div class="a1688-api-account-main">
      <div class="a1688-api-avatar">${escapeHtml((acc.account_name || '8').slice(0, 2).toUpperCase())}</div>
      <div>
        <strong>${escapeHtml(acc.account_name || '账号待补')}</strong>
        <span class="a1688-api-role">${escapeHtml(acc.account_type || '')} · ${escapeHtml(acc.account_role || '')}</span>
        <div class="a1688-api-account-sub">授权时间 ${escapeHtml(acc.authorized_at || '待补')} · 核对 ${escapeHtml(acc.verified_at || '待补')}</div>
      </div>
      <a class="a1688-api-source" href="${escapeHtml(acc.source_url || '#')}" target="_blank" rel="noopener">去 1688 查看 ↗</a>
    </div>
    <div class="a1688-api-account-grid">
      <div><span class="k">AppKey</span><strong>${escapeHtml(acc.app_key || '待补')}</strong></div>
      <div><span class="k">应用</span><strong>${escapeHtml(acc.app_name || '待补')}</strong><small>${escapeHtml(acc.app_status || '')} · ${escapeHtml(acc.scene || '')}</small></div>
      <div><span class="k">方案</span><strong>${escapeHtml(acc.solution || '待补')}</strong><small>v${escapeHtml(acc.solution_version || '待补')} · ${escapeHtml(acc.solution_valid_from || '')} → ${escapeHtml(acc.solution_valid_to || '')}</small></div>
      <div><span class="k">流量</span><strong>${escapeHtml(acc.traffic_limit || '待补')}</strong></div>
    </div>`;
  $('api-summary').innerHTML = `
    <div><strong>${escapeHtml(String(summary.total || 0))}</strong><span>接口</span></div>
    <div><strong>${escapeHtml(String(summary.read || 0))}</strong><span>只查看</span></div>
    <div><strong class="warn">${escapeHtml(String(summary.write || 0))}</strong><span>会改动</span></div>
    <div><strong>${escapeHtml(String(summary.messages || 0))}</strong><span>消息</span></div>`;
  const q = (state.api.q || '').trim().toLowerCase();
  const kind = state.api.kind;
  const filterRows = (items) => (items || []).filter((row) => {
    if (kind !== 'all' && row.kind !== kind) return false;
    if (!q) return true;
    return [row.name, row.title, row.description, row.category].filter(Boolean).join(' ').toLowerCase().includes(q);
  });
  const visible = (caps.groups || []).map((group) => ({ ...group, items: filterRows(group.items) })).filter((group) => group.items.length);
  if (!visible.length) {
    groups.innerHTML = '<div class="a1688-note">没有匹配的接口。搜索“收藏”会看到边界说明：API 不提供收藏列表读取。</div>';
  } else {
    groups.innerHTML = visible.map((group) => `
      <article class="a1688-api-group">
        <div class="a1688-api-group-head"><h3>${escapeHtml(group.name)}</h3><span>${escapeHtml(String(group.count))} 个 · 只查看 ${escapeHtml(String(group.read))} / 会改动 ${escapeHtml(String(group.write))}</span></div>
        <div class="a1688-api-rows">
          ${group.items.map((row) => `
            <div class="a1688-api-row">
              <div class="a1688-api-row-main">
                <div class="a1688-api-row-title">${escapeHtml(row.title)} <span class="a1688-api-tag ${row.kind}">${row.kind === 'write' ? '写操作' : '查询'}</span></div>
                <code>${escapeHtml(row.name)}</code>
                <p>${escapeHtml(row.description || '')}</p>
                ${row.risk ? `<p class="a1688-api-risk">${escapeHtml(row.risk)}</p>` : ''}
              </div>
              <div class="a1688-api-row-actions">
                <button type="button" class="${row.kind === 'write' ? 'a1688-ghost-btn a1688-api-write-btn' : 'a1688-solid-btn'}" data-api-call="${escapeHtml(row.name)}">${row.kind === 'write' ? '高级写调用' : '高级查询'}</button>
                <a href="${escapeHtml(row.doc_url)}" target="_blank" rel="noopener">文档 ↗</a>
              </div>
            </div>`).join('')}
        </div>
      </article>`).join('');
  }
  $('api-message-list').innerHTML = (caps.messages || []).map((msg) => `
    <div class="a1688-api-message"><span>${escapeHtml(msg.category)}</span><strong>${escapeHtml(msg.title)}</strong><code>${escapeHtml(msg.name)}</code></div>`).join('');
}

function wbFieldControl(field, index) {
  const id = `wbf-${index}`;
  const base = `data-wb-key="${escapeHtml(field.key)}" data-wb-type="${escapeHtml(field.type || 'text')}"`;
  if (field.type === 'select') {
    return `<select id="${id}" ${base}>${(field.options || []).map((option) => `<option value="${escapeHtml(option.value)}" ${String(field.default || '') === String(option.value) ? 'selected' : ''}>${escapeHtml(option.label)}</option>`).join('')}</select>`;
  }
  if (field.type === 'textarea') {
    return `<textarea id="${id}" ${base} placeholder="${escapeHtml(field.placeholder || '')}">${escapeHtml(String(field.default ?? ''))}</textarea>`;
  }
  return `<input id="${id}" ${base} type="${field.type === 'number' ? 'number' : 'text'}" value="${escapeHtml(String(field.default ?? ''))}" placeholder="${escapeHtml(field.placeholder || '')}" />`;
}

function wbFieldHtml(field, index) {
  return `<label class="a1688-wb-field ${field.type === 'textarea' ? 'wide' : ''}">
    <span>${escapeHtml(field.label)}${field.required ? '<em>必填</em>' : ''}</span>
    ${wbFieldControl(field, index)}
    ${field.placeholder ? `<small>${escapeHtml(field.placeholder)}</small>` : ''}
  </label>`;
}

function wbFieldGroups(fields) {
  const groups = [];
  const map = new Map();
  fields.forEach((field) => {
    const name = field.group || '填写条件';
    if (!map.has(name)) { map.set(name, []); groups.push(name); }
    map.get(name).push(field);
  });
  return groups.map((name) => `<section class="a1688-wb-form-group"><h4>${escapeHtml(name)}</h4><div class="a1688-wb-fields">${map.get(name).map((field, i) => wbFieldHtml(field, i)).join('')}</div></section>`).join('');
}

function openWorkbenchOp(apiName) {
  const found = wbSceneOf(apiName);
  if (!found) return;
  const op = found.op;
  state.api.current = op;
  const isWrite = op.kind === 'write';
  const fields = op.fields || [];
  const sceneName = found.scene.name;
  const autoNote = /支付|付款|下单|创建订单/.test(`${op.label} ${op.cta}`) ? '不会自动付款。' : '不会自动替你操作。';
  const confirmLine = sceneName === '订单'
    ? '我已核对订单、商品和金额，确认执行这一笔'
    : '我已核对这次要改的内容，确认执行这一步';
  const defaultJson = fields.length ? '' : JSON.stringify(op.template || {}, null, 2);
  $('modal-root').innerHTML = `<div class="a1688-modal-mask"><div class="a1688-modal a1688-wb-modal">
    <div class="a1688-modal-head">
      <div><h3>${escapeHtml(op.label)}</h3><span class="a1688-modal-kicker">${escapeHtml(sceneName)} · ${isWrite ? '会改动 1688 · 提交前确认' : '只查看 · 不改动'}</span></div>
      <button class="a1688-ghost-btn" data-close type="button">关闭</button>
    </div>
    <div class="a1688-modal-body">
      <div class="a1688-wb-op-summary">
        <p>${escapeHtml(op.brief || op.description || '')}</p>
        <div><span>${escapeHtml(op.title || '')}</span><a href="${escapeHtml(op.doc_url || '#')}" target="_blank" rel="noopener">官方文档 ↗</a></div>
      </div>
      ${isWrite ? `<div class="a1688-wb-warning"><strong>这一步会改动 1688</strong><span>${escapeHtml(op.risk || '会改变 1688 账号或交易状态。')} 只有你点提交才会执行，${autoNote}</span></div>` : ''}
      ${op.requires_file ? `<div class="a1688-wb-warning file"><strong>需要上传文件</strong><span>这一步要上传退款凭证文件；当前页面还不能选文件，为避免误以为已上传，这里先不提交。请到 1688 后台完成上传。</span></div>` : ''}
      ${fields.length ? wbFieldGroups(fields) : `<div class="a1688-wb-no-fields">这个动作不用填表，直接点按钮就能查看；需要更复杂的条件时，再展开下面的高级填写。</div>`}
      <details class="a1688-wb-advanced">
        <summary>高级填写${fields.length ? '（一般不用）' : '（需要复杂条件）'}</summary>
        <textarea id="wb-json" spellcheck="false" placeholder="不填就按上面的表单来；填了以这里为准">${escapeHtml(defaultJson)}</textarea>
        <small>留空就用上面的表单；只有特殊条件才需要填这里。</small>
      </details>
      <div class="a1688-wb-form-msg" id="wb-form-msg" hidden></div>
      ${isWrite && !op.requires_file ? `<div class="a1688-wb-confirm-box">
        <label><input type="checkbox" id="wb-confirm" /> ${confirmLine}</label>
        <label>输入操作名确认：<input id="wb-confirm-text" autocomplete="off" placeholder="${escapeHtml(op.cta || '确认执行')}" /></label>
        <small>请输入「${escapeHtml(op.cta || '确认执行')}」后再提交，只对这一次有效。</small>
      </div>` : ''}
      <div class="a1688-wb-call-result" id="wb-call-result" hidden></div>
    </div>
    <div class="a1688-modal-foot">
      <button class="a1688-ghost-btn" data-close type="button">取消</button>
      ${op.requires_file
        ? `<a class="a1688-solid-btn" href="${escapeHtml(op.doc_url || '#')}" target="_blank" rel="noopener">打开官方文档</a>`
        : `<button class="a1688-solid-btn" id="wb-submit" type="button">${escapeHtml(op.cta || (isWrite ? '确认并执行' : '执行查询'))}</button>`}
    </div>
  </div></div>`;
  $('modal-root').querySelectorAll('[data-close]').forEach((btn) => btn.addEventListener('click', closeModal));
  $('modal-root').querySelector('.a1688-modal-mask').addEventListener('click', (ev) => { if (ev.target.classList.contains('a1688-modal-mask')) closeModal(); });
  const submit = $('wb-submit');
  if (submit) submit.addEventListener('click', runWorkbenchOp);
}

function readWbForm(fields) {
  const values = {};
  (fields || []).forEach((field) => {
    const input = document.querySelector(`[data-wb-key="${CSS.escape(field.key)}"]`);
    if (!input) return;
    let value = input.value;
    if (field.type === 'number') value = value === '' ? '' : Number(value);
    if (field.list_split && typeof value === 'string') {
      value = value.split(field.list_split).map((item) => item.trim()).filter(Boolean);
    }
    if (value === '' || (Array.isArray(value) && !value.length)) return;
    values[field.key] = value;
  });
  return values;
}

function buildWbParams(op, values, jsonText) {
  if (jsonText && jsonText.trim()) {
    const parsed = JSON.parse(jsonText);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('高级参数必须是 JSON 对象');
    return parsed;
  }
  if (op.builder === 'order') {
    const address = {};
    const cargo = {};
    ['fullName', 'mobile', 'phone', 'provinceText', 'cityText', 'areaText', 'townText', 'address', 'postCode'].forEach((key) => {
      const value = values[`address.${key}`];
      if (value !== undefined && value !== '') address[key] = value;
    });
    ['offerId', 'specId', 'quantity'].forEach((key) => {
      const value = values[`cargo.${key}`];
      if (value !== undefined && value !== '') cargo[key] = value;
    });
    const params = {};
    if (values.flow) params.flow = values.flow;
    if (values.message) params.message = values.message;
    params.addressParam = address;
    params.cargoParamList = [cargo];
    return params;
  }
  const params = {};
  (op.fields || []).forEach((field) => {
    const value = values[field.key];
    if (value === undefined || value === '') return;
    if (field.list_split && !Array.isArray(value)) {
      params[field.key] = String(value).split(field.list_split).map((item) => item.trim()).filter(Boolean);
    } else {
      params[field.key] = value;
    }
  });
  if (op.param_root === 'param') {
    const nested = { ...params };
    if (nested.pageNum !== undefined) nested.pageNum = String(nested.pageNum);
    if (nested.pageSize !== undefined) nested.pageSize = String(nested.pageSize);
    return { param: nested };
  }
  return params;
}

function validateWbFields(fields, values) {
  const missing = (fields || []).filter((field) => field.required && (values[field.key] === undefined || values[field.key] === '')).map((field) => field.label);
  if (missing.length) throw new Error(`还差必填：${missing.join('、')}`);
}

async function runWorkbenchOp() {
  const op = state.api.current;
  if (!op) return;
  const msg = $('wb-form-msg');
  const resultBox = $('wb-call-result');
  const showMsg = (text) => { if (!msg) return; msg.hidden = false; msg.textContent = text; };
  try {
    const values = readWbForm(op.fields || []);
    validateWbFields(op.fields || [], values);
    const params = buildWbParams(op, values, $('wb-json')?.value || '');
    const isWrite = op.kind === 'write';
    const payload = { api_name: op.api, params };
    if (isWrite) {
      if (!$('wb-confirm')?.checked) throw new Error('请先勾选确认，确认这次要改的内容');
      payload.confirm = true;
      const phrase = op.cta || '确认执行';
      const typed = ($('wb-confirm-text')?.value || '').trim();
      if (typed !== phrase) throw new Error(`确认语句不对：请输入“${phrase}”`);
      payload.confirm_text = op.api;
    }
    const btn = $('wb-submit');
    if (btn) { btn.disabled = true; btn.textContent = '正在提交…'; }
    if (resultBox) { resultBox.hidden = false; resultBox.className = 'a1688-wb-call-result'; resultBox.innerHTML = '<span>正在向 1688 提交…</span>'; }
    const res = await api('/api/v1/ops/ali1688_api_call', { method: 'POST', body: payload });
    const d = res.data || {};
    state.api.result = {
      ok: true,
      op,
      raw: d.raw ?? d.data ?? {},
      data: d.data ?? {},
      calledAt: d.called_at || '',
    };
    closeModal();
    renderWbResult();
    toast(`${op.label}：${isWrite ? '已提交' : '已查到'}`);
  } catch (err) {
    if (resultBox) {
      resultBox.hidden = false;
      resultBox.className = 'a1688-wb-call-result bad';
      resultBox.innerHTML = `<strong>这次没成功</strong><span>${escapeHtml(err.message || '未知错误')}</span>${err.hint ? `<small>${escapeHtml(err.hint)}</small>` : ''}`;
    }
    showMsg(err.message || '请检查填写内容');
    state.api.result = { ok: false, op, error: err };
    renderWbResult();
    const btn = $('wb-submit');
    if (btn) { btn.disabled = false; btn.textContent = op.cta || (op.kind === 'write' ? '确认并执行' : '执行查询'); }
  }
}

function wbRowsOf(raw) {
  const candidates = [
    raw?.result, raw?.orderPreviewResuslt, raw?.list, raw?.rows,
    raw?.items, raw?.data, raw?.paymentAgreements, raw?.resultList,
  ];
  for (const value of candidates) if (Array.isArray(value)) return value;
  if (Array.isArray(raw)) return raw;
  return null;
}

function wbTotalOf(raw, rows) {
  const value = raw?.totalRecord ?? raw?.totalRecords ?? raw?.total ?? raw?.count;
  return value != null ? String(value) : String(rows?.length || 0);
}

function wbValue(value, key = '') {
  if (value === null || value === undefined || value === '') return '<span class="a1688-wb-empty-cell">待补</span>';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) {
    if (key === 'domainInPlatforms') return escapeHtml(value.join('、'));
    if (key === 'relationDesc') {
      return escapeHtml(value.map((item) => {
        if (typeof item === 'string') return item;
        return item.description || item.code || '';
      }).filter(Boolean).join('、'));
    }
    if (value.length && value.every((item) => typeof item !== 'object')) return escapeHtml(value.join('、'));
  }
  if (typeof value === 'object') {
    const text = JSON.stringify(value);
    return `<span class="a1688-wb-json-cell" title="${escapeHtml(text)}">${escapeHtml(text.slice(0, 100))}${text.length > 100 ? '…' : ''}</span>`;
  }
  return escapeHtml(String(value));
}

function wbLabel(key) {
  return WB_LABELS[key] || key;
}

function wbTable(rows) {
  const objects = rows.filter((row) => row && typeof row === 'object' && !Array.isArray(row));
  if (!objects.length) {
    return `<div class="a1688-wb-chips">${rows.slice(0, 30).map((row) => `<span>${wbValue(row)}</span>`).join('')}</div>`;
  }
  const columns = [];
  objects.slice(0, 20).forEach((row) => Object.keys(row).forEach((key) => { if (!columns.includes(key)) columns.push(key); }));
  const cols = columns.slice(0, 7);
  const body = objects.slice(0, 60).map((row) => `<tr>${cols.map((key) => `<td>${wbValue(row[key], key)}</td>`).join('')}</tr>`).join('');
  return `<div class="a1688-wb-table-wrap"><table class="a1688-wb-table"><thead><tr>${cols.map((key) => `<th>${escapeHtml(wbLabel(key))}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>${objects.length > 60 ? `<div class="a1688-wb-table-note">只显示前 60 条；完整数据见原始返回。</div>` : ''}`;
}

function wbDetail(obj, title = '返回详情') {
  const entries = Object.entries(obj || {}).filter(([key]) => !['success', 'code', 'message'].includes(key));
  return `<div class="a1688-wb-detail"><div class="a1688-wb-detail-head">${escapeHtml(title)}</div><div class="a1688-wb-kv">${entries.map(([key, value]) => `<div class="k">${escapeHtml(wbLabel(key))}</div><div class="v">${wbValue(value, key)}</div>`).join('')}</div></div>`;
}

function renderWbResult() {
  const box = $('wb-result');
  if (!box) return;
  const result = state.api.result;
  if (!result) { box.innerHTML = ''; return; }
  const op = result.op || {};
  if (!result.ok) {
    const err = result.error || {};
    box.innerHTML = `<section class="a1688-wb-result bad">
      <div class="a1688-wb-result-head"><div><span class="a1688-eyebrow">结果</span><h3>${escapeHtml(op.label || '操作没有完成')}</h3></div><span class="a1688-wb-badge error">这次没成功</span></div>
      <div class="a1688-wb-error"><strong>${escapeHtml(err.code || '没有执行')}</strong><p>${escapeHtml(err.message || '请检查填写内容')}</p>${err.hint ? `<small>${escapeHtml(err.hint)}</small>` : ''}<a href="${escapeHtml(op.doc_url || '#')}" target="_blank" rel="noopener">查看官方说明 ↗</a></div>
    </section>`;
    return;
  }
  const raw = result.raw || {};
  const rows = wbRowsOf(raw);
  let body = '';
  if (rows) {
    const total = Number(wbTotalOf(raw, rows));
    body = rows.length ? `${wbTable(rows)}<div class="a1688-wb-result-foot">${total > 0 ? `共 ${escapeHtml(String(total))} 条 · 显示 ${Math.min(rows.length, 60)} 条` : `本页 ${Math.min(rows.length, 60)} 条`}</div>` : `<div class="a1688-wb-empty"><strong>没有记录</strong><span>1688 返回 0 条，不补演示数据。</span></div>`;
  } else if (raw && typeof raw === 'object') {
    const nested = raw.result && typeof raw.result === 'object' ? raw.result : raw;
    body = wbDetail(nested, '结果详情');
  } else {
    body = `<div class="a1688-wb-chips"><span>${wbValue(raw)}</span></div>`;
  }
  box.innerHTML = `<section class="a1688-wb-result">
    <div class="a1688-wb-result-head"><div><span class="a1688-eyebrow">最近一次结果</span><h3>${escapeHtml(op.label || '查询结果')}</h3><small>${escapeHtml(result.calledAt || '')}</small></div><button class="a1688-ghost-btn" id="wb-result-close" type="button">清空结果</button></div>
    ${body}
    <details class="a1688-wb-raw"><summary>原始数据（技术查看）</summary><pre>${escapeHtml(JSON.stringify(raw, null, 2).slice(0, 26000))}</pre></details>
  </section>`;
  const close = $('wb-result-close');
  if (close) close.addEventListener('click', () => { state.api.result = null; renderWbResult(); });
}

function openApiCall(row) {
  if (!row) return;
  state.api.current = row;
  const isWrite = row.kind === 'write';
  $('modal-root').innerHTML = `<div class="a1688-modal-mask"><div class="a1688-modal a1688-api-call-modal">
    <div class="a1688-modal-head">
      <div><h3>${escapeHtml(row.title)}</h3><span class="a1688-modal-kicker">${isWrite ? '写操作 · 执行前必须二次确认' : '查询接口 · 只读调用'}</span></div>
      <button class="a1688-ghost-btn" data-close type="button">关闭</button>
    </div>
    <div class="a1688-modal-body">
      <div class="a1688-api-call-meta"><span>${escapeHtml(row.namespace)}/${escapeHtml(row.name)}</span><a href="${escapeHtml(row.doc_url)}" target="_blank" rel="noopener">官方文档 ↗</a></div>
      ${isWrite ? `<div class="a1688-api-warning"><strong>这是写操作</strong><span>${escapeHtml(row.risk || '会改变 1688 账号或交易状态。')} 系统不会自动执行，也不会自动支付。</span></div>` : ''}
      <label class="a1688-api-param-label">参数 JSON（按官方文档填写）
        <textarea id="api-params" spellcheck="false">${escapeHtml(JSON.stringify(row.template || {}, null, 2))}</textarea>
      </label>
      ${isWrite ? `<div class="a1688-api-confirm-box">
        <label><input type="checkbox" id="api-confirm" /> 我已核对参数，确认要执行这个写操作</label>
        <label>再次输入接口名确认：<input id="api-confirm-text" autocomplete="off" placeholder="${escapeHtml(row.name)}" /></label>
      </div>` : ''}
      <div class="a1688-api-call-result" id="api-call-result" hidden></div>
    </div>
    <div class="a1688-modal-foot">
      <button class="a1688-ghost-btn" data-close type="button">取消</button>
      <button class="a1688-solid-btn" id="api-call-submit" type="button">${isWrite ? '确认并执行' : '执行调用'}</button>
    </div>
  </div></div>`;
  $('modal-root').querySelectorAll('[data-close]').forEach((btn) => btn.addEventListener('click', closeModal));
  $('modal-root').querySelector('.a1688-modal-mask').addEventListener('click', (ev) => { if (ev.target.classList.contains('a1688-modal-mask')) closeModal(); });
  $('api-call-submit').addEventListener('click', runApiCall);
}

async function runApiCall() {
  const row = state.api.current;
  const result = $('api-call-result');
  if (!row || !result) return;
  let params;
  try {
    params = JSON.parse($('api-params').value || '{}');
    if (!params || typeof params !== 'object' || Array.isArray(params)) throw new Error('参数必须是 JSON 对象');
  } catch (err) {
    result.hidden = false;
    result.className = 'a1688-api-call-result bad';
    result.innerHTML = `<strong>参数不是合法 JSON 对象</strong><span>${escapeHtml(err.message || '请检查括号和引号')}</span>`;
    return;
  }
  const payload = { api_name: row.name, params };
  if (row.kind === 'write') {
    payload.confirm = !!($('api-confirm')?.checked);
    payload.confirm_text = ($('api-confirm-text')?.value || '').trim();
  }
  const btn = $('api-call-submit');
  btn.disabled = true;
  btn.textContent = '调用中…';
  result.hidden = false;
  result.className = 'a1688-api-call-result';
  result.innerHTML = '<span>正在向 1688 查询…</span>';
  try {
    const res = await api('/api/v1/ops/ali1688_api_call', { method: 'POST', body: payload });
    const d = res.data || {};
    const text = JSON.stringify(d.raw ?? d.data ?? d, null, 2);
    result.className = 'a1688-api-call-result ok';
    result.innerHTML = `<strong>${escapeHtml(row.title)} · 调用成功</strong><span>${escapeHtml(d.called_at || '')}</span><pre>${escapeHtml(text.slice(0, 24000))}${text.length > 24000 ? '\n…（已截断显示）' : ''}</pre>`;
    toast('1688 接口调用成功');
  } catch (err) {
    result.className = 'a1688-api-call-result bad';
    result.innerHTML = `<strong>调用失败</strong><span>${escapeHtml(err.message || '未知错误')}</span>${err.hint ? `<small>${escapeHtml(err.hint)}</small>` : ''}`;
  } finally {
    btn.disabled = false;
    btn.textContent = row.kind === 'write' ? '确认并执行' : '执行调用';
  }
}

// ---------------------------------------------------------------- 接口配置

function openConnectorModal() {
  const c = state.connector || {};
  const on = !!c.configured;
  const secretHint = c.app_secret_present ? '已保存 · 留空不改' : '待补';
  const tokenHint = c.access_token_present ? '已保存 · 留空不改' : '待补';
  const credFields = `<div class="a1688-form">
        <label class="a1688-form-row"><span>应用编号（AppKey）</span><input id="cfg-app-key" autocomplete="off" placeholder="当前 ${escapeHtml(c.app_key || '未填')}" /></label>
        <label class="a1688-form-row"><span>应用密钥（AppSecret）</span><input id="cfg-app-secret" type="password" autocomplete="new-password" placeholder="${escapeHtml(secretHint)}" /></label>
        <label class="a1688-form-row"><span>访问令牌（AccessToken）</span><input id="cfg-access-token" type="password" autocomplete="new-password" placeholder="${escapeHtml(tokenHint)}" /></label>
        <label class="a1688-form-row"><span>刷新令牌（RefreshToken）</span><input id="cfg-refresh-token" type="password" autocomplete="new-password" placeholder="${c.refresh_token_present ? '已保存 · 留空不改' : '可选，用来自动换新令牌'}" /></label>
      </div>`;
  $('modal-root').innerHTML = `<div class="a1688-modal-mask"><div class="a1688-modal a1688-setup-modal">
    <div class="a1688-modal-head">
      <div><h3>连接 1688 账号</h3><span class="a1688-modal-kicker">${on ? '已经连接；一般不用动，换账号时再来' : '连接一次，之后就能搜货和查订单'}</span></div>
      <button class="a1688-ghost-btn" data-close type="button">关闭</button>
    </div>
    <div class="a1688-modal-body">
      <div class="a1688-setup-status ${on ? 'ok' : ''}">
        <span class="dot"></span><strong>${on ? '1688 已连接' : '1688 还没连接'}</strong>
        <span>${on ? `应用编号 ${controlText(c.app_key || '已存')}` : '把开放平台给的 3 个凭证填进来，就能搜货'}</span>
      </div>

      ${on ? `<details class="a1688-cfg-advanced"><summary>更换连接凭证（一般不用改）</summary>${credFields}</details>` : credFields}

      <details class="a1688-cfg-advanced">
        <summary>高级设置（技术人员用，一般不用改）</summary>
        <div class="a1688-form">
          <label class="a1688-form-row"><span>搜索功能名</span><input id="cfg-search-api" autocomplete="off" value="${escapeHtml(c.search_api || 'com.alibaba.fenxiao/product.keywords.search')}" /></label>
          <label class="a1688-form-row"><span>商品详情功能名</span><input id="cfg-detail-api" autocomplete="off" value="${escapeHtml(c.detail_api || 'com.alibaba.fenxiao/alibaba.fenxiao.productInfo.get')}" /></label>
        </div>
        <div class="a1688-cfg-token-row">
          <button class="a1688-ghost-btn" id="cfg-refresh-token-btn" type="button" ${c.refresh_token_present ? '' : 'disabled'}>换新访问令牌</button>
          <span>${c.refresh_token_present ? '访问令牌约 10 小时过期，可在这里换新。' : '没有刷新令牌时，只能手动粘贴新的访问令牌。'}</span>
        </div>
      </details>

      <details class="a1688-cfg-help">
        <summary>这些值从哪里来？</summary>
        <ol>
          <li>登录 <a href="https://open.1688.com/" target="_blank" rel="noopener">open.1688.com</a>，打开「电商工作台」应用，复制应用编号和应用密钥。</li>
          <li>确认账号已开通买家采购要用的功能：搜商品、看详情、查订单。</li>
          <li>完成账号授权，拿到访问令牌；有刷新令牌时，过期可以自动换新。</li>
          <li>回到这里粘贴，点「保存并连接」。连接失败会直接显示 1688 的原话，不会吞错。</li>
        </ol>
      </details>

      <div class="a1688-cfg-result" id="cfg-result" hidden></div>
    </div>
    <div class="a1688-modal-foot">
      <button class="a1688-ghost-btn" data-close type="button">关闭</button>
      <button class="a1688-solid-btn" id="cfg-save" type="button">${on ? '测试连接' : '保存并连接'}</button>
    </div>
  </div></div>`;
  $('modal-root').querySelectorAll('[data-close]').forEach((btn) => btn.addEventListener('click', closeModal));
  $('modal-root').querySelector('.a1688-modal-mask').addEventListener('click', (ev) => { if (ev.target.classList.contains('a1688-modal-mask')) closeModal(); });
  $('cfg-save').addEventListener('click', saveAndTest);
  const refreshBtn = $('cfg-refresh-token-btn');
  if (refreshBtn) refreshBtn.addEventListener('click', refreshToken);
}

function cfgResult(kind, text, hint = '') {
  const box = $('cfg-result');
  if (!box) return;
  box.hidden = false;
  box.className = `a1688-cfg-result ${kind || ''}`;
  box.innerHTML = `<strong>${controlText(text)}</strong>${hint ? `<span>${controlText(hint)}</span>` : ''}`;
}

async function saveAndTest() {
  const payload = {};
  const fields = [
    ['app_key', 'cfg-app-key'],
    ['app_secret', 'cfg-app-secret'],
    ['access_token', 'cfg-access-token'],
    ['refresh_token', 'cfg-refresh-token'],
    ['search_api', 'cfg-search-api'],
    ['detail_api', 'cfg-detail-api'],
  ];
  fields.forEach(([key, id]) => {
    const value = ($(id)?.value || '').trim();
    if (value) payload[key] = value;
  });
  if (!Object.keys(payload).length) {
    if (!state.connector?.configured) {
      cfgResult('bad', '还没有填写连接信息', '至少填应用编号、应用密钥、访问令牌三项。');
      return;
    }
    const btn = $('cfg-save');
    btn.disabled = true;
    btn.textContent = '测试中…';
    try {
      const keyword = ($('q').value || '').trim() || '折叠椅';
      const test = await api('/api/v1/ops/ali1688_test', { method: 'POST', body: { keyword } });
      if (test.data?.ok) {
        cfgResult('ok', `连接正常，试搜返回 ${test.data.count ?? 0} 条`, `测试词：${keyword}。`);
        btn.textContent = '已连接 ✓';
        btn.disabled = false;
      } else {
        const err = test.data?.error || {};
        cfgResult('bad', err.message || test.data?.message || '连接没成功', err.hint || '连接信息还在，按上面的提示检查账号状态。');
        btn.textContent = '重新测试';
        btn.disabled = false;
      }
    } catch (err) {
      cfgResult('bad', err.message || '测试失败', '检查本机服务是否在运行。');
      btn.textContent = '测试连接';
      btn.disabled = false;
    }
    return;
  }
  const btn = $('cfg-save');
  btn.disabled = true;
  btn.textContent = '保存中…';
  try {
    const saved = await api('/api/v1/ops/ali1688_credentials', { method: 'POST', body: payload });
    state.connector = { ...(state.connector || {}), ...(saved.data || {}) };
    renderConnector();
    cfgResult('ok', '已保存到本机', '正在试搜 3 条，确认能不能用…');
    const keyword = ($('q').value || '').trim() || '折叠椅';
    const test = await api('/api/v1/ops/ali1688_test', { method: 'POST', body: { keyword } });
    if (test.data?.ok) {
      cfgResult('ok', `连接成功，试搜返回 ${test.data.count ?? 0} 条`, `测试词：${keyword}。现在可以继续搜货。`);
      btn.textContent = '已连接 ✓';
      btn.disabled = false;
      if (!document.getElementById('cfg-start')) {
        const start = document.createElement('button');
        start.id = 'cfg-start';
        start.className = 'a1688-solid-btn';
        start.type = 'button';
        start.textContent = '开始选品';
        start.addEventListener('click', () => {
          closeModal();
          if (($('q').value || '').trim()) runSearch(1);
          else $('q').focus();
        });
        $('cfg-save').after(start);
      }
      state.live.configured = true;
      renderTabs();
    } else {
      const err = test.data?.error || {};
      cfgResult('bad', err.message || test.data?.message || '连接没成功', err.hint || '连接信息已保存，但还没连通；按上面的提示继续排查。');
      btn.textContent = '重新测试';
      btn.disabled = false;
    }
  } catch (err) {
    cfgResult('bad', err.message || '保存失败', '检查本机服务是否在运行；连接信息不会写进日志。');
    btn.textContent = '保存并连接';
    btn.disabled = false;
  }
}

async function refreshToken() {
  const btn = $('cfg-refresh-token-btn');
  if (btn) { btn.disabled = true; btn.textContent = '刷新中…'; }
  try {
    const res = await api('/api/v1/ops/ali1688_refresh', { method: 'POST', body: {} });
    state.connector = { ...(state.connector || {}), ...(res.data || {}) };
    renderConnector();
    cfgResult('ok', '访问令牌已刷新并写入本机', res.data?.expires_in ? `有效期约 ${Math.round(res.data.expires_in / 3600)} 小时。` : '');
    if (btn) { btn.disabled = false; btn.textContent = '换新访问令牌'; }
  } catch (err) {
    cfgResult('bad', err.message || '刷新失败', '访问令牌过期时，需要重新授权一次。');
    if (btn) { btn.disabled = false; btn.textContent = '换新访问令牌'; }
  }
}

function closeModal() {
  $('modal-root').innerHTML = '';
}

// ---------------------------------------------------------------- 入池与转档

async function addToPool(items) {
  const valid = items.filter(canPool);
  if (!valid.length) {
    toast('这些商品缺少可用编号，暂时不能加入候选池；先打开 1688 查看商品详情。', 'bad');
    return;
  }
  if (valid.length < items.length) toast(`跳过 ${items.length - valid.length} 条缺少商品编号的，其他先加入`, 'bad');
  try {
    const res = await api('/api/v1/ops/offer_pool_add', { method: 'POST', body: { items: valid } });
    const s = res.data.summary || {};
    const changed = (s.created || 0) + (s.updated || 0);
    toast(`已加入候选池：新增 ${s.created || 0} 条，更新 ${s.updated || 0} 条`);
    state.selected.clear();
    state.live.items = state.live.items.filter((row) => !valid.some((item) => itemKey(item) === itemKey(row)));
    await loadFrame();
    state.tab = 'pool';
    render();
    if (!changed) toast('这些商品已经在候选池里，不用重复加入');
  } catch (err) {
    toast(err.message || '加入候选池失败', 'bad');
  }
}

async function importOffer(offerId) {
  const offer = state.pool.all.find((o) => String(o.offer_id) === String(offerId));
  if (!offer) return;
  try {
    const res = await api(`/api/v1/m1/offers/${encodeURIComponent(offer.offer_id)}/import`, { method: 'POST' });
    const productId = res.data?.products?.[0]?.product_id;
    toast(productId ? `已建档为商品 #${productId}` : '已建档');
    offer.status = 'imported';
    render();
    if (productId) {
      try {
        const sku = `ALI-${String(offer.offer_id).slice(-6)}`;
        const listing = await api('/api/v1/m3/listing_generate', { method: 'POST', body: { product_id: productId, overrides: { sku } } });
        toast(`已生成上架草稿 #${listing.data.id}`);
        setTimeout(() => { location.href = `/pages/上架编辑.html?id=${listing.data.id}`; }, 700);
      } catch (err) {
        toast(`商品已建档，但上架草稿没生成：${err.message || '未知错误'}`, 'bad');
      }
    }
  } catch (err) {
    toast(err.message || '建档失败', 'bad');
  }
}

// ---------------------------------------------------------------- 抽屉

function openDrawerShell(title, sub) {
  $('drawer-title').textContent = title || '商品详情';
  $('drawer-sub').innerHTML = sub || '';
  $('drawer').classList.add('on');
  $('drawer').setAttribute('aria-hidden', 'false');
  $('drawer-mask').classList.add('on');
}
function closeDrawer() {
  $('drawer').classList.remove('on');
  $('drawer').setAttribute('aria-hidden', 'true');
  $('drawer-mask').classList.remove('on');
  state.current = null;
}

function detailAvailable() {
  return state.connector?.capabilities?.product_detail_available === true;
}

function detailLockedHtml() {
  return `<div class="a1688-note bad"><strong>还缺商品详情</strong>：现在只拿到搜索结果里的价格、供应商；重量、尺寸、材质、阶梯价还没拿到。可以先打开 1688 看，或让账号开通商品详情功能。</div>`;
}

function openLive(item) {
  const detailReady = detailAvailable();
  state.current = { kind: 'live', item };
  openDrawerShell(item.title || '商品详情', `商品编号 ${escapeHtml(itemKey(item))} · 来自 1688 搜索结果`);
  $('drawer-body').innerHTML = liveDetailHtml(item) + (detailReady ? '' : detailLockedHtml());
  if (detailReady) {
    $('drawer-foot').innerHTML = `
      <button class="a1688-ghost-btn" id="d-open-1688" type="button" ${item.detail_url ? '' : 'disabled'}>打开 1688</button>
      <button class="a1688-ghost-btn" id="d-preview" type="button">预览完整详情</button>
      <button class="a1688-solid-btn" id="d-add" type="button">补全详情并加入候选池</button>`;
    $('d-open-1688').addEventListener('click', () => { if (item.detail_url) window.open(item.detail_url, '_blank', 'noopener'); });
    $('d-preview').addEventListener('click', () => previewLiveDetail(item));
    $('d-add').addEventListener('click', async () => {
      const btn = $('d-add');
      btn.disabled = true;
      btn.textContent = '正在补全…';
      try {
        const res = await api('/api/v1/ops/offer_detail_sync', { method: 'POST', body: { offer_id: item.offer_id || item.open_offer_id } });
        const s = res.data.pool?.summary || {};
        toast(`已加入候选池：新增 ${s.created || 0} 条，更新 ${s.updated || 0} 条`);
        closeDrawer();
        await loadFrame();
        state.tab = 'pool';
        render();
        if (item.offer_id) openPool(item.offer_id);
      } catch (err) {
        btn.disabled = false;
        btn.textContent = '补全详情并加入候选池';
        toast(err.message || '补全详情失败', 'bad');
      }
    });
  } else {
    $('drawer-foot').innerHTML = `
      <button class="a1688-ghost-btn" id="d-open-1688" type="button" ${item.detail_url ? '' : 'disabled'}>打开 1688</button>
      <button class="a1688-ghost-btn" id="d-apply-detail" type="button">如何开通商品详情</button>`;
    $('d-open-1688').addEventListener('click', () => { if (item.detail_url) window.open(item.detail_url, '_blank', 'noopener'); });
    $('d-apply-detail').addEventListener('click', () => window.open('https://open.1688.com/develop/app', '_blank', 'noopener'));
  }
}

function liveDetailHtml(item) {
  const img = item.image
    ? `<img class="img" src="${escapeHtml(item.image)}" alt="" />`
    : '<div class="img noimg">1688 没有返回主图</div>';
  const tags = (item.tags || []).slice(0, 8);
  const ladder = Array.isArray(item.price_ladder) ? item.price_ladder : [];
  return `
    <div class="a1688-note"><strong>先看这些</strong>：价格、起订量、供应商来自搜索结果；重量、尺寸、材质、阶梯价还没拿到，补全详情后再核对，不用默认值猜。</div>
    <div class="a1688-detail-hero">
      ${img}
      <div class="meta">
        <div class="price">${priceText(item)}</div>
        <div class="moq">${item.moq != null ? `${escapeHtml(item.moq)} ${escapeHtml(item.unit || '件')}起批` : '起订量待补'} ${item.stock != null ? ` · 库存 ${escapeHtml(item.stock)}` : ''}</div>
        <div class="title">${escapeHtml(item.title || '标题待补')}</div>
        <div class="tags">${tagHtml(tags)}</div>
      </div>
    </div>
    <div class="a1688-block">
      <h4>商品基本信息</h4>
      <div class="a1688-kv">
        ${kv('商品编号', item.offer_id || item.open_offer_id)}
        ${kv('供应商', item.supplier_name)}
        ${kv('发货地', item.ship_from)}
        ${kv('评分', item.rating)}
        ${kv('48h 发货', item.ship_48h == null ? null : (item.ship_48h ? '是' : '否'))}
        ${kv('一件代发', item.is_one_psale == null ? null : (item.is_one_psale ? '是' : '否'))}
        ${kv('包邮', item.is_free_postage == null ? null : (item.is_free_postage ? '是' : '否'))}
      </div>
    </div>
    <div class="a1688-block">
      <h4>阶梯价</h4>
      ${ladder.length ? `<div class="a1688-kv">${ladder.map((tier) => kv(`${tier.min_qty}${tier.max_qty ? `–${tier.max_qty}` : '+'} 件`, `¥${tier.price}`)).join('')}</div>` : '<div class="a1688-kv"><div class="k">阶梯价</div><div class="v"><span class="pending">补全详情后可见</span></div></div>'}
    </div>
    <div class="a1688-block">
      <h4>商品标签</h4>
      ${tags.length ? `<div class="a1688-thumbs">${tags.map((tag) => `<span style="font-size:10px;border:1px solid #e5e7eb;padding:2px 6px;color:#6b7280">${escapeHtml(tag)}</span>`).join('')}</div>` : '<p style="font-size:11px;color:#8a919b;margin:0">这次没有返回标签。</p>'}
    </div>`;
}

async function previewLiveDetail(item) {
  try {
    const res = await api(`/api/v1/ops/offer_detail_live?offer_id=${encodeURIComponent(item.offer_id || item.open_offer_id)}`);
    const detail = res.data.detail || {};
    $('drawer-body').innerHTML = `
      <div class="a1688-note ok">完整详情已拿到，这里只是预览；点底部「补全详情并加入候选池」才会保存。</div>
      ${liveDetailHtml(item)}
      <div class="a1688-block">
        <h4>补全后多出来的信息</h4>
        <div class="a1688-kv">
          ${kv('完整标题', detail.title)}
          ${kv('类目', detail.category_path || detail.category_id)}
          ${kv('图片数', (detail.images || []).length)}
          ${kv('详情最低价', detail.price_min)}
          ${kv('起订量', detail.moq)}
          ${kv('库存', detail.stock)}
          ${kv('供货商', detail.supplier_name)}
          ${kv('重量', detail.weight)}
        </div>
      </div>`;
  } catch (err) {
    $('drawer-body').insertAdjacentHTML('afterbegin', `<div class="a1688-note bad">完整详情读取失败：${escapeHtml(err.message || '未知错误')}</div>`);
  }
}

async function openPool(offerId) {
  state.current = { kind: 'pool', offerId };
  openDrawerShell('候选商品详情', `正在读取商品编号 ${escapeHtml(offerId)}…`);
  $('drawer-body').innerHTML = '<div class="a1688-note">读取候选详情…</div>';
  $('drawer-foot').innerHTML = '';
  try {
    const { data: o } = await api(`/api/v1/m1/offers/${encodeURIComponent(offerId)}`);
    renderPoolDetail(o);
  } catch (err) {
    $('drawer-body').innerHTML = `<div class="a1688-note bad">读取失败：${escapeHtml(err.message || '未知错误')}</div>`;
  }
}

function renderPoolDetail(o) {
  const imgs = Array.isArray(o.images) ? o.images.filter((img) => img.path) : [];
  const ladder = Array.isArray(o.price_ladder) ? o.price_ladder : [];
  const attrs = o.attributes || {};
  const freight = o.freight_json || {};
  const supplier = o.supplier || {};
  const missing = Array.isArray(o.missing) ? o.missing : [];
  const first = imgs[0];
  openDrawerShell(o.title || `候选商品 ${o.offer_id}`, `商品编号 ${escapeHtml(o.offer_id)} · ${escapeHtml(o.category_path || '类目待补')} · ${escapeHtml(o.supplier_name || '供应商待补')}`);
  $('drawer-body').innerHTML = `
    ${missing.length ? `<div class="a1688-note"><strong>还差 ${missing.length} 项资料</strong>：${missing.map((m) => escapeHtml(m)).join('、')}。建档前建议补全详情或打开 1688 核对。</div>` : '<div class="a1688-note ok">资料看起来齐了；建档后还要过上架检查。</div>'}
    <div class="a1688-detail-hero">
      ${first ? `<img class="img" src="${escapeHtml(imgSrcOf(first))}" referrerpolicy="no-referrer" alt="" />` : '<div class="img noimg">无主图</div>'}
      <div class="meta">
        <div class="price">${priceText(o)}</div>
        <div class="moq">${o.moq != null ? `${escapeHtml(o.moq)} 件起` : '起订待补'} ${o.stock != null ? ` · 库存 ${escapeHtml(o.stock)}` : ''}</div>
        <div class="title">${escapeHtml(o.title || '未命名候选')}</div>
        <div class="tags">${statusChip(o.status)} ${o.is_test ? '<span class="muted">样例</span>' : ''}</div>
      </div>
    </div>
    <div class="a1688-block">
      <h4>采购信息</h4>
      <div class="a1688-kv">
        ${kv('商品编号', o.offer_id)}
        ${kv('类目', o.category_path)}
        ${kv('供应商', o.supplier_name)}
        ${kv('供应商编号', o.supplier_id)}
        ${kv('评分', o.supplier_rating ?? supplier.rating)}
        ${kv('回头率', o.supplier_repeat_rate ?? supplier.repeat_rate)}
        ${kv('48h 发货', o.ship_48h == null ? null : (o.ship_48h ? '是' : '否'))}
        ${kv('一件代发', o.dropship == null ? null : (o.dropship ? '是' : '否'))}
        ${kv('跨境', o.cross_border == null ? null : (o.cross_border ? '是' : '否'))}
        ${kv('发货地', o.ship_from)}
      </div>
    </div>
    <div class="a1688-block">
      <h4>阶梯价</h4>
      ${ladder.length ? `<div class="a1688-kv">${ladder.map((tier) => kv(`${tier.min_qty}${tier.max_qty ? `–${tier.max_qty}` : '+'} 件`, `¥${tier.price}`)).join('')}</div>` : '<div class="a1688-kv"><div class="k">阶梯价</div><div class="v"><span class="pending">待补</span></div></div>'}
    </div>
    <div class="a1688-block">
      <h4>运费与代发</h4>
      <div class="a1688-kv">
        ${kv('首重', freight.first_weight_g != null ? `${freight.first_weight_g}g / ¥${freight.first_fee ?? '—'}` : null)}
        ${kv('续重', freight.additional_weight_g != null ? `${freight.additional_weight_g}g / ¥${freight.additional_fee ?? '—'}` : null)}
        ${kv('运费备注', freight.note)}
        ${kv('箱规', o.pack_qty)}
      </div>
    </div>
    <div class="a1688-block">
      <h4>规格和尺寸</h4>
      <div class="a1688-kv">
        ${Object.keys(attrs).length ? Object.entries(attrs).map(([key, value]) => kv(key, value)).join('') : kv('属性', null)}
        ${kv('重量', o.weight_g != null ? `${o.weight_g} g` : null)}
        ${kv('尺寸', o.dims_json)}
      </div>
    </div>
    <div class="a1688-block">
      <h4>图片 <span style="color:#8a919b;font-weight:400">${imgs.length} 张</span></h4>
      ${imgs.length ? `<div class="a1688-thumbs">${imgs.slice(0, 20).map((img) => `<img src="${escapeHtml(imgSrcOf(img))}" data-zoom="${escapeHtml(imgSrcOf(img))}" loading="lazy" referrerpolicy="no-referrer" alt="" />`).join('')}</div>` : '<p style="font-size:11px;color:#8a919b;margin:0">没有图片，暂时不能上架。</p>'}
    </div>
    <div class="a1688-block">
      <h4>这条货源的记录</h4>
      <div class="a1688-kv">
        ${kv('保存时间', fmtTime(o.collected_at))}
        ${kv('1688 链接', o.detail_url)}
      </div>
    </div>`;
  $('drawer-body').querySelectorAll('[data-zoom]').forEach((img) => {
    img.addEventListener('click', () => zoomImage(img.dataset.zoom));
  });
  $('drawer-foot').innerHTML = `
    <button class="a1688-ghost-btn" id="d-reject" type="button">不采用</button>
    <button class="a1688-ghost-btn" id="d-pick" type="button">标为重点</button>
    <button class="a1688-ghost-btn" id="d-open-page" type="button" ${o.detail_url ? '' : 'disabled'}>打开 1688</button>
    <button class="a1688-solid-btn" id="d-import" type="button" ${o.status === 'imported' ? 'disabled' : ''}>${o.status === 'imported' ? '已建档' : '建档并生成上架草稿'}</button>`;
  $('d-reject').addEventListener('click', () => setStatus(o, 'rejected'));
  $('d-pick').addEventListener('click', () => setStatus(o, 'picked'));
  $('d-open-page').addEventListener('click', () => { if (o.detail_url) window.open(o.detail_url, '_blank', 'noopener'); });
  $('d-import').addEventListener('click', () => importOffer(o.offer_id));
}

async function setStatus(o, status) {
  try {
    await api('/api/v1/ops/offer_status', { method: 'POST', body: { offer_id: o.id, status } });
    o.status = status;
    toast(status === 'rejected' ? '已标记不采用' : '已标为重点');
    closeDrawer();
    await loadFrame();
  } catch (err) {
    toast(err.message || '标记失败', 'bad');
  }
}

function zoomImage(url) {
  $('modal-root').innerHTML = `<div class="a1688-modal-mask"><div class="a1688-modal" style="width:min(860px,94vw)">
    <div class="a1688-modal-head"><h3>图片预览</h3><button class="a1688-ghost-btn" data-close type="button">关闭</button></div>
    <div class="a1688-modal-body"><img src="${escapeHtml(url)}" style="max-width:100%;display:block;margin:0 auto" alt="" /></div>
  </div></div>`;
  $('modal-root').querySelector('[data-close]').addEventListener('click', closeModal);
  $('modal-root').querySelector('.a1688-modal-mask').addEventListener('click', (ev) => { if (ev.target.classList.contains('a1688-modal-mask')) closeModal(); });
}

// ---------------------------------------------------------------- 事件

function submitSearch() {
  if (state.tab === 'pool') { state.pool.page = 1; render(); return; }
  if (state.tab === 'favorites' || state.tab === 'api') state.tab = 'live';
  runSearch(1);
}
$('btn-search').addEventListener('click', submitSearch);
$('q').addEventListener('keydown', (ev) => {
  if (ev.key !== 'Enter') return;
  ev.preventDefault();
  submitSearch();
});
$('q').addEventListener('input', () => { if (state.tab === 'pool') { state.pool.page = 1; render(); } });
$('tab-live').addEventListener('click', () => { state.tab = 'live'; state.selected.clear(); render(); });
$('tab-pool').addEventListener('click', () => { state.tab = 'pool'; state.selected.clear(); state.pool.page = 1; render(); });
$('tab-favorites').addEventListener('click', () => { state.tab = 'favorites'; state.selected.clear(); render(); loadFavoritesStatus(); });
$('tab-api').addEventListener('click', () => { state.tab = 'api'; state.selected.clear(); render(); loadCapabilities(); });
$('api-search').addEventListener('input', () => {
  state.api.q = $('api-search').value || '';
  if (state.tab === 'api' && state.api.caps) renderDevDirectory(state.api.caps);
});
$('api-kinds').addEventListener('click', (ev) => {
  const btn = ev.target.closest('[data-api-kind]');
  if (!btn) return;
  state.api.kind = btn.dataset.apiKind || 'all';
  $('api-kinds').querySelectorAll('[data-api-kind]').forEach((b) => b.classList.toggle('on', b === btn));
  if (state.api.caps) renderDevDirectory(state.api.caps);
});
$('wb-scenes').addEventListener('click', (ev) => {
  const btn = ev.target.closest('[data-wb-scene]');
  if (!btn) return;
  state.api.scene = btn.dataset.wbScene;
  state.api.result = null;
  renderWbScenes(state.api.caps?.workbench || []);
  renderWbScene();
  renderWbResult();
});
$('wb-scene').addEventListener('click', (ev) => {
  const jump = ev.target.closest('[data-wb-jump]');
  if (jump) {
    document.getElementById(jump.dataset.wbJump)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    return;
  }
  const btn = ev.target.closest('[data-wb-op]');
  if (!btn) return;
  openWorkbenchOp(btn.dataset.wbOp);
});
$('api-refresh').addEventListener('click', () => loadCapabilities(true));
$('api-groups').addEventListener('click', (ev) => {
  const btn = ev.target.closest('[data-api-call]');
  if (!btn) return;
  openApiCall(apiRow(btn.dataset.apiCall));
});
$('btn-filter').addEventListener('click', openFilterModal);
$('fav-sync-btn').addEventListener('click', () => syncFavorites());
$('fav-login-btn').addEventListener('click', () => startFavoritesLogin(true));
$('fav-login-again').addEventListener('click', () => startFavoritesLogin(true));
$('fav-open-page').addEventListener('click', () => {
  window.open('https://purchase.1688.com/favorites/favorite_offer.htm', '_blank', 'noopener');
});
$('fav-import-btn').addEventListener('click', () => $('fav-file').click());
$('fav-file').addEventListener('change', handleFavoritesFile);
$('fav-download').addEventListener('click', () => {
  window.open('/api/v1/ops/favorites_snapshot', '_blank', 'noopener');
});
$('btn-connector').addEventListener('click', openConnectorModal);
$('btn-refresh').addEventListener('click', () => loadFrame().then(() => toast('已刷新候选池')).catch((err) => toast(err.message || '刷新失败', 'bad')));
$('sortlinks').querySelectorAll('[data-sortval]').forEach((btn) => {
  btn.addEventListener('click', () => {
    let val = btn.dataset.sortval;
    if (btn.dataset.priceSort) val = $('sort').value === 'price_asc' ? 'price_desc' : 'price_asc';
    $('sort').value = val;
    state.pool.page = 1;
    render();
  });
});
$('drawer-close').addEventListener('click', closeDrawer);
$('drawer-mask').addEventListener('click', closeDrawer);
$('btn-bulk-add').addEventListener('click', () => addToPool(state.live.items.filter((item) => state.selected.has(itemKey(item)))));
$('btn-clear-sel').addEventListener('click', () => { state.selected.clear(); renderGrid(); renderBulk(); });

loadFrame().then(() => {
  if (INITIAL_QUERY) {
    $('q').value = INITIAL_QUERY;
    runSearch(1);
    return;
  }
  if (state.tab === 'favorites') loadFavoritesStatus();
  if (state.tab === 'api') loadCapabilities();
}).catch((err) => toast(err.message || '读取候选池失败', 'bad'));
