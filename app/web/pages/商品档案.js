import '/nav.js';
import { api, toast, fmtTime, escapeHtml } from '/app.js';

const $ = (id) => document.getElementById(id);

const SOURCE_LABEL = { '1688': '1688', own: '自有', erp: 'ERP', manual: '手填', pod: 'POD', tiktok_shop: 'TikTok商城' };
const STATUS = {
  draft: ['草稿', ''],
  enriched: ['已补全', 'ok'],
  ready: ['可上架', 'ok'],
  locked: ['已锁定', 'warn'],
  listed: ['已上架', 'info'],
  archived: ['已归档', ''],
  rejected: ['已驳回', 'bad'],
};
const FIELD_LABEL = {
  title: '商品标题', title_en: '英文标题', category_id: '类目', category_path: '类目路径',
  cost_cny: '成本(CNY)', weight_g: '重量(g)', dims: '长宽高(mm)', dims_json: '尺寸',
  material: '材质', color: '颜色', style: '风格', structure: '结构/组成', accessories: '配件',
  capacity: '容量/数量', official_sellpoints: '官方卖点', verified_facts: '已核实事实',
  creative_constraints: '创作约束', unknowns: '未知项', brand: '品牌', description: '描述',
  source_ref: '来源编号', main_image: '主图', package_qty: '包装数量', max_load_kg: '承重(kg)',
  origin_country: '原产国', supplier_name: '供应商', supplier_id: '供应商 ID', stock: '库存',
  shipping_from: '发货地', price_ladder: '价格阶梯', moq: '起批量', detail_url: '来源链接',
  feature: '特点', voltage: '电压', power: '功率', load: '承重', dimension: '尺寸',
  weight: '重量', package_weight_g: '包裹重量(g)', dims_mm: '包裹尺寸(mm)', unit: '单位',
  pack_qty: '每包数量', tiktok_category_id: 'TikTok 类目', brand_id: '品牌 ID', gtin: 'GTIN',
  contains_chemical: '含化学品', contains_carcinogen: '含致癌物', battery_type: '电池类型',
  dangerous_flag: '危险品', ai_disclosed: 'AI 披露', created_at: '创建时间', updated_at: '更新时间',
  price_min: '商城售价下限', price_max: '商城售价上限', price_origin_min: '商城原价下限',
  currency: '币种', sold_count: '商城销量', rating: '商品评分', review_count: '评论数',
  shop_name: '店铺名', shop_id: '店铺 ID', shop_rating: '店铺评分', shop_followers: '店铺粉丝',
  shipping_name: '配送方式', shipping_lead_time: '预计送达', shipping_free: '是否包邮',
  shipping_fee: '运费', tiktok_category: 'TikTok 类目名', finish: '表面工艺', theme: '主题',
  voltage: '电压(V)', power: '功率(W)', feature: '特点',
};

const CATEGORY_LABEL = {
  'Home Storage': '家居收纳', Office: '办公', Travel: '旅行', auto_storage: '车载收纳',
  'car-care': '汽车护理', 'home-storage': '家居收纳', home_shelf: '家居置物架',
  home_storage: '家居收纳', kitchen_rack: '厨房置物架', outdoor_chair: '户外椅', pet_bed: '宠物窝',
};

const SRC_LABEL = {
  '1688': '1688', own: '自有', erp: 'ERP', manual: '人工', ai: 'AI', supplier: '供应商',
  import: '导入', missing: '缺失', pod: 'POD', tiktok_pdp: 'TikTok 页面',
  tiktok_shop: 'TikTok商城',
};

const ICON = {
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></svg>',
  edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 20h4l10-10-4-4L4 16v4Z"/><path d="m14 6 4 4"/></svg>',
  more: '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="19" cy="12" r="1.7"/></svg>',
  chev: '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m6 9 6 6 6-6"/></svg>',
  arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
};

const state = {
  view: 'table',
  tab: 'all',
  page: 1,
  size: 50,
  q: '',
  category: '',
  score: '',
  sort: 'score_desc',
  noImage: false,
  attention: false,
  total: 0,
  tkPage: 1,
  tkTotal: 0,
  selected: new Set(),
  summary: {},
  expanded: new Map(),
  current: null,
  currentId: null,
};

/* ------------------------------------------------------------------ 基础工具 */

function chip(text, kind = '') { return `<span class="pa-tag ${kind}">${escapeHtml(text)}</span>`; }

function statusMeta(status) {
  const [label, dot] = STATUS[status] || [status || '—', ''];
  return { label, dot };
}

function readinessOf(p) {
  const score = Number(p.completeness?.score || 0);
  const imageCount = Number(p.image_count || 0);
  const missing = (p.completeness?.missing || []).filter((key) => key !== 'main_image');
  const issues = [];
  if (imageCount === 0) issues.push({ code: 'no_image', label: '缺主图', level: 'bad' });
  if (missing.length) issues.push({ code: 'missing_fields', label: `缺 ${missing.length} 项必填`, level: 'warn', fields: missing });
  if (score < 90 && imageCount > 0 && !missing.length) issues.push({ code: 'low_score', label: `完整度 ${score}%`, level: 'warn' });
  const level = issues.some((x) => x.level === 'bad') ? 'bad' : (issues.length ? 'warn' : 'ok');
  return { ok: !issues.length, level, label: issues[0]?.label || '可上架', issues, missing, score };
}

function displayStatus(p) {
  if (p.status === 'archived') return { label: '已归档', dot: '' };
  if (p.status === 'ready' && !readinessOf(p).ok) return { label: '需关注', dot: 'warn' };
  return statusMeta(p.status);
}

function fmtShort(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n) => String(n).padStart(2, '0');
  if (d.getFullYear() === new Date().getFullYear()) return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  return `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())}`;
}

function assetUrl(id) { return `/api/v1/m2/asset?id=${id}`; }

function fieldValue(p, key) {
  const field = (p.fields || {})[key];
  return field ? field.value : '';
}

function sourceBadge(source) {
  const label = SRC_LABEL[source] || source || '缺失';
  const cls = SRC_LABEL[source] ? `s-${source}` : 's-missing';
  return `<span class="pa-src ${cls}">${escapeHtml(label)}</span>`;
}

function confidenceText(value) {
  if (value === null || value === undefined || value === '') return '—';
  const n = Number(value);
  if (Number.isNaN(n)) return escapeHtml(String(value));
  if (n <= 1) return `${Math.round(n * 100)}%`;
  return `${Math.round(n)}%`;
}

function meter(score, className = '') {
  const kind = score >= 90 ? '' : score >= 60 ? 'warn' : 'bad';
  return `<span class="pa-meter ${kind} ${className}"><i style="width:${Math.max(0, Math.min(100, Number(score) || 0))}%"></i></span>`;
}

function empty(text = '待补') { return `<span class="empty">${escapeHtml(text)}</span>`; }

/* ------------------------------------------------------------------ 筛选与请求 */

function scoreRange(value) {
  if (value === '90-') return { min_completeness: 90 };
  if (value === '60-89') return { min_completeness: 60, max_completeness: 89 };
  if (value === '-59') return { max_completeness: 59 };
  return {};
}

function buildFilters() {
  const filters = { exclude_archived: 1, sort: state.sort };
  if (state.tab === 'listed') {
    filters.status = 'listed';
  } else if (state.tab === 'review') {
    filters.status = 'ready';
  } else if (state.tab === 'attention') {
    filters.attention = 1;
  } else if (state.tab === 'off') {
    delete filters.exclude_archived;
    filters.status = 'archived';
  } else if (state.tab === 'draft') {
    filters.status = 'draft';
  } else if (state.tab === 'deleted') {
    delete filters.exclude_archived;
    filters.status = 'rejected';
  } else if (state.tab === 'ready') {
    filters.ready_ok = 1;
  } else if (state.tab === 'enriched') {
    filters.status = 'enriched';
  } else if (state.tab === 'archived') {
    delete filters.exclude_archived;
    filters.status = 'archived';
  }
  if (state.q) filters.q = state.q;
  if (state.category) filters.category = state.category;
  Object.assign(filters, scoreRange(state.score));
  if (state.noImage) filters.has_image = 0;
  if (state.attention) filters.attention = 1;
  return filters;
}

function queryString(filters, extra = {}) {
  const params = new URLSearchParams();
  Object.entries({ ...filters, ...extra }).forEach(([key, value]) => {
    if (value === undefined || value === null || value === '') return;
    params.set(key, String(value));
  });
  return params.toString();
}

/* ------------------------------------------------------------------ 汇总卡、状态页签 */

function activeSummary() {
  return state.summary;
}

function renderAlert() {
  const total = state.summary.active_total ?? 0;
  const node = $('demo-alert');
  if (total <= 0) {
    node.hidden = true;
    return;
  }
  $('demo-alert-text').innerHTML = state.summary.all_test_data
    ? `<strong>示例数据</strong> · ${total} 条`
    : `<strong>本地档案</strong> · ${total} 条；缺字段标「待补」`;
  node.hidden = false;
}

function renderChips() {
  const s = activeSummary();
  $('chip-no-image-n').textContent = s.no_image ?? 0;
  $('chip-attention-n').textContent = s.missing_products ?? 0;
  $('chip-no-image').classList.toggle('on', state.noImage);
  $('chip-attention').classList.toggle('on', state.attention);
}

function renderCards() {
  const cards = $('cards');
  if (!cards) return;
  const s = activeSummary();
  const data = [
    {
      title: '待补字段', num: s.missing_products ?? 0, unit: '条档案',
      note: `平均完整度 ${s.avg_completeness ?? 0}%，缺的字段按必填项算，不用行业均值补。`,
      action: 'attention', label: '查看待补',
    },
    {
      title: '缺主图', num: s.no_image ?? 0, unit: '条档案',
      note: '缺主图不能直接上架；先补素材，再进产品发布队列。',
      action: 'no-image', label: '查看缺图',
    },
    {
      title: '待建上架', num: s.unlisted ?? 0, unit: '条可上架',
      note: '必填齐全、有主图，但还没有上架草稿；可直接建 Listing。',
      action: 'ready', label: '查看可上架',
    },
  ];
  $('cards').innerHTML = data.map((item) => `
    <article class="pa-card">
      <div class="pa-card-title">${escapeHtml(item.title)}</div>
      <div class="pa-card-main"><span class="pa-card-num">${item.num}</span><span class="pa-card-unit">${escapeHtml(item.unit)}</span></div>
      <div class="pa-card-note">${escapeHtml(item.note)}</div>
      <button class="pa-card-cta" type="button" data-card-action="${item.action}">${escapeHtml(item.label)} ${ICON.arrow}</button>
    </article>`).join('');
  $('cards').querySelectorAll('[data-card-action]').forEach((btn) => btn.addEventListener('click', () => {
    if (btn.dataset.cardAction === 'no-image') {
      state.noImage = true; state.attention = false; state.tab = 'all';
    } else if (btn.dataset.cardAction === 'attention') {
      state.attention = false; state.tab = 'attention';
    } else {
      state.tab = 'ready'; state.noImage = false; state.attention = false;
    }
    state.page = 1;
    syncToolbar();
    renderStatusTabs();
    loadList();
  }));

}

function renderStatusTabs() {
  const s = activeSummary();
  const byStatus = s.by_status || {};
  const tabs = [
    ['all', '全部', null, '全部本地档案'],
    ['listed', '在售', byStatus.listed ?? 0, '本地口径：已上架'],
    ['review', '审核中', byStatus.ready ?? 0, '本地口径：可上架'],
    ['attention', '需要关注', s.attention ?? 0, '缺字段或未达上架条件'],
    ['off', '已下架', byStatus.archived ?? 0, '本地口径：已归档'],
    ['draft', '草稿', byStatus.draft ?? 0, '本地草稿'],
    ['deleted', '已删除', byStatus.rejected ?? 0, '本地口径：已驳回'],
  ];
  $('status-tabs').innerHTML = tabs.map(([key, label, count, hint]) => `
    <button type="button" data-tab="${key}" title="${escapeHtml(hint)}" class="${state.tab === key ? 'on' : ''}">
      ${escapeHtml(label)}${count === null ? '' : ` <span class="count">${count}</span>`}
    </button>`).join('');
  $('status-tabs').querySelectorAll('[data-tab]').forEach((btn) => btn.addEventListener('click', () => {
    state.tab = btn.dataset.tab;
    state.page = 1;
    state.selected.clear();
    renderStatusTabs();
    loadList();
  }));
}

function populateCategories() {
  const select = $('category');
  const current = state.category;
  const byCategory = activeSummary().by_category || {};
  const keys = Object.keys(byCategory).sort((a, b) => a.localeCompare(b, 'zh-CN'));
  select.innerHTML = `<option value="">全部类目</option>` + keys.map((key) => {
    const count = byCategory[key];
    return `<option value="${escapeHtml(key)}">${escapeHtml(key)} (${count})</option>`;
  }).join('');
  select.value = current;
}

function syncToolbar() {
  $('q').value = state.q;
  $('category').value = state.category;
  $('score').value = state.score;
  $('sort').value = state.sort;
  $('chip-no-image').classList.toggle('on', state.noImage);
  $('chip-attention').classList.toggle('on', state.attention);
}

/* ------------------------------------------------------------------ 列表 */

async function loadSummary() {
  const { data } = await api('/api/v1/m2/summary');
  state.summary = data || {};
  renderAlert();
  renderCards();
  renderChips();
  renderStatusTabs();
  populateCategories();
}

function emptyStateHtml() {
  const hasAny = Number(state.summary?.active_total ?? 0) > 0;
  const title = hasAny ? '没有匹配的商品档案' : '暂无商品档案';
  const hint = hasAny
    ? '换筛选条件，或新建第一条档案。缺字段不补默认值。'
    : '新建商品或导入资料包后，第一条档案会出现在这里；缺字段不补默认值。';
  return `<div class="pa-empty"><strong>${title}</strong>${hint}</div>`;
}

async function loadList() {
  const isMirror = state.view === 'tiktok';
  const showArchiveChrome = !isMirror;
  const cards = $('cards');
  if (cards) cards.style.display = showArchiveChrome ? '' : 'none';
  $('status-tabs').style.display = showArchiveChrome ? '' : 'none';
  ['category', 'score', 'sort', 'chip-no-image', 'chip-attention', 'view-toggle'].forEach((id) => {
    const node = $(id);
    if (node) node.style.display = showArchiveChrome ? '' : 'none';
  });
  $('q').placeholder = isMirror ? '搜索镜像商品标题' : '搜索商品名称、ID 或 SKU';
  ['btn-export', 'btn-new', 'btn-import', 'btn-tts-import'].forEach((id) => {
    const btn = $(id);
    if (btn) btn.style.display = showArchiveChrome ? '' : 'none';
  });

  if (isMirror) {
    await loadTikTok();
    return;
  }

  state.selected.clear();
  updateBulkBar();
  const filters = buildFilters();
  const params = queryString(filters, { page: state.page, size: state.size });
  const { data, meta } = await api(`/api/v1/m2/products?${params}`);
  state.total = meta.total || 0;
  $('list-meta').textContent = `共 ${state.total} 条 · 第 ${state.page}/${Math.max(1, Math.ceil(state.total / state.size))} 页`;
  if (!data.length) {
    if (state.view === 'card') $('list').innerHTML = emptyStateHtml();
    else renderTableView([]);
    $('pager').innerHTML = pagerHtml(state.total, state.page, state.size);
    wirePager();
    return;
  }
  if (state.view === 'card') renderCardView(data);
  else renderTableView(data);
  $('pager').innerHTML = pagerHtml(state.total, state.page, state.size);
  wirePager();
}

function productTags(p) {
  const tags = [];
  if (p.is_test) tags.push(['示例', '']);
  if (p.image_count === 0) tags.push(['缺图', 'red']);
  const missing = p.completeness?.missing || [];
  if (missing.length) tags.push([`待补 ${missing.length}`, 'amber']);
  if (p.variant_count > 0) tags.push([`${p.variant_count} SKU`, 'blue']);
  return tags.slice(0, 4).map(([text, kind]) => chip(text, kind)).join('');
}

function productCell(p) {
  const thumb = p.thumb_id
    ? `<img src="${assetUrl(p.thumb_id)}" alt="" loading="lazy" data-thumb />`
    : '';
  return `<div class="pa-prod">
    <div class="pa-thumb ${p.thumb_id ? '' : 'empty'}">${thumb || '无图'}</div>
    <div class="pa-prod-main">
      <a class="pa-title" href="/pages/商品编辑.html?id=${p.id}" title="${escapeHtml(p.title || '打开商品编辑页')}">${escapeHtml(p.title || '未命名商品')}</a>
      <div class="pa-sub">
        <span>ID <span class="mono">${p.id}</span></span>
        <button class="pa-copy" type="button" data-copy="${p.id}" title="复制本地 ID">${ICON.copy}</button>
        ${sourceBadge(p.source_type)}
        <span class="pa-src-ref">· ${escapeHtml(p.source_ref || '无编号')}</span>
      </div>
      <div class="pa-tags">${productTags(p)}</div>
    </div>
  </div>`;
}

function perfCell(p) {
  const score = Number(p.completeness?.score || 0);
  const missing = (p.completeness?.missing || []).length;
  const tone = score >= 90 ? 'ok' : score >= 60 ? 'warn' : 'bad';
  return `<div class="pa-perf">
    <div class="pa-perf-line">完整度 <b class="${tone}">${score}%</b></div>
    <div class="pa-sub">字段 ${p.field_count || 0} · 素材 ${p.image_count || 0}</div>
    <div class="pa-sub">缺失 ${missing}</div>
    <button class="pa-link" type="button" data-open="${p.id}" data-tab="evidence">字段证据 ›</button>
  </div>`;
}

function statusCell(p) {
  const meta = displayStatus(p);
  return `<div class="pa-status-cell">
    <div class="pa-status-line"><span class="pa-dot ${meta.dot}"></span>${escapeHtml(meta.label)}</div>
    <div class="pa-sub">${escapeHtml(fmtShort(p.updated_at))}</div>
  </div>`;
}

function stockCell(p) {
  const hasVariants = Number(p.variant_count || 0) > 0;
  const stock = p.stock_total;
  const low = hasVariants && Number(stock || 0) <= 0;
  return `<div class="pa-stock-line ${low ? 'low' : ''}">
    ${hasVariants && stock !== null && stock !== undefined ? `${stock}<span class="unit">件</span>` : empty()}
    <button class="pa-icon-btn" type="button" data-open="${p.id}" data-tab="variants" title="${hasVariants ? '改库存 / 看 SKU' : '还没有库存单位'}">${ICON.edit}</button>
  </div>
  <div class="pa-sub">${hasVariants ? `${p.variant_count} 个库存单位${p.zero_sku_count ? ` · ${p.zero_sku_count} 个 0 库存` : ''}` : '无 SKU 变体'}</div>`;
}

function priceCell(p) {
  const min = p.price_min === null || p.price_min === undefined || p.price_min === '' ? '' : String(p.price_min);
  const max = p.price_max === null || p.price_max === undefined || p.price_max === '' ? '' : String(p.price_max);
  const symbol = p.currency ? ({ USD: 'US$', CNY: '¥', EUR: '€', GBP: '£', JPY: 'JP¥' }[p.currency] || `${p.currency} `) : '';
  const range = min ? `${symbol}${min}${max && max !== min ? `–${max}` : ''}` : '';
  if (range) {
    return `<div class="pa-price-main">${escapeHtml(range)}</div>
    <div class="pa-sub">SKU 价${p.cost_cny ? ` · 成本 ¥${escapeHtml(String(p.cost_cny))}` : ' · 成本待补'}${p.latest_listing_id ? ` · Listing #${p.latest_listing_id}` : ''}</div>`;
  }
  return `<div class="pa-price-main">${p.cost_cny ? `¥${escapeHtml(String(p.cost_cny))}` : empty()} <small>成本</small></div>
  <div class="pa-sub">${p.latest_listing_id ? `Listing #${p.latest_listing_id}` : '售价待补'}</div>`;
}

function growthCell(p) {
  if (p.status === 'archived') return `<span class="pa-sub">—</span>`;
  const r = readinessOf(p);
  const kind = r.level === 'bad' ? 'red' : r.level === 'warn' ? 'amber' : 'teal';
  const issueText = (r.issues || []).map((x) => x.label).filter((label) => label && label !== r.label);
  const detail = r.ok
    ? (p.latest_listing_id ? '已建 Listing 草稿' : '可去产品发布队列')
    : (issueText.length ? issueText.slice(0, 2).join(' · ') : '按必填项检查');
  return `<div class="pa-growth">${chip(r.label, kind)}<span class="pa-sub">${escapeHtml(detail)}</span></div>`;
}

function rowHtml(p) {
  const hasVariants = Number(p.variant_count || 0) > 0;
  const selected = state.selected.has(Number(p.id));
  const variantRow = hasVariants ? `
    <tr class="pa-expand-row" data-expand-for="${p.id}">
      <td colspan="8">
        <div class="pa-expand" id="vexp-wrap-${p.id}">
          <button class="pa-vbar" type="button" data-expand="${p.id}">
            ${ICON.chev}<span>${p.variant_count} 个库存单位</span><span class="muted">展开改库存 / 价格</span>
          </button>
          <div class="pa-subtable-wrap" id="vexp-${p.id}" hidden></div>
        </div>
      </td>
    </tr>` : '';
  return `<tr data-row="${p.id}" class="${selected ? 'is-selected' : ''}">
    <td class="pa-check"><input type="checkbox" data-select="${p.id}" ${selected ? 'checked' : ''} /></td>
    <td>${productCell(p)}</td>
    <td>${perfCell(p)}</td>
    <td>${statusCell(p)}</td>
    <td>${stockCell(p)}</td>
    <td>${priceCell(p)}</td>
    <td class="pa-col-growth">${growthCell(p)}</td>
    <td class="pa-col-ops">
      <div class="pa-ops">
        <a class="pa-icon-btn" href="/pages/商品编辑.html?id=${p.id}" title="打开商品编辑页" aria-label="打开商品编辑页">${ICON.edit}</a>
        <button class="pa-icon-btn" type="button" data-menu="${p.id}" title="更多操作">${ICON.more}</button>
      </div>
    </td>
  </tr>${variantRow}`;
}

function renderTableView(rows) {
  const body = rows.length
    ? rows.map(rowHtml).join('')
    : `<tr class="pa-empty-row"><td colspan="8">${emptyStateHtml()}</td></tr>`;
  $('list').innerHTML = `<div class="pa-table-wrap"><table class="pa-table">
    <colgroup>
      <col class="c-check" /><col class="c-prod" /><col class="c-perf" />
      <col class="c-status" /><col class="c-stock" /><col class="c-price" />
      <col class="c-growth" /><col class="c-ops" />
    </colgroup>
    <thead><tr>
      <th class="pa-check"><input type="checkbox" id="check-all" /></th>
      <th>商品</th>
      <th>表现</th>
      <th>状态</th>
      <th>库存</th>
      <th>价格</th>
      <th class="pa-col-growth">商品成长状态</th>
      <th class="pa-col-ops">操作</th>
    </tr></thead>
    <tbody>${body}</tbody>
  </table></div>`;
  wireTable(rows);
}

function sortIcon() {
  return `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" style="opacity:.65"><path d="M8 5v14M4 15l4 4 4-4M16 19V5M12 9l4-4 4 4"/></svg>`;
}

function renderCardView(rows) {
  $('list').innerHTML = `<div class="pa-grid">${rows.map((p) => {
    const meta = displayStatus(p);
    const score = Number(p.completeness?.score || 0);
    const r = readinessOf(p);
    return `<button class="pa-pcard" type="button" data-open="${p.id}">
      <div class="media">
        ${p.thumb_id ? `<img src="${assetUrl(p.thumb_id)}" alt="" loading="lazy" data-thumb />` : `<div class="empty">无图</div>`}
        <span class="badge">${chip(meta.label, meta.dot === 'bad' ? 'red' : meta.dot === 'warn' ? 'amber' : meta.dot === 'ok' ? 'teal' : '')}</span>
        <span class="idx">${p.image_count || 0} 图 · ${p.variant_count || 0} SKU</span>
      </div>
      <div class="body">
        <span class="name">${escapeHtml(p.title || '未命名商品')}</span>
        <span class="meta"><span>${escapeHtml(SOURCE_LABEL[p.source_type] || p.source_type || '—')} · ${escapeHtml(p.source_ref || '无编号')}</span><span>${escapeHtml(p.category_path || CATEGORY_LABEL[p.category_id] || p.category_id || '类目待补')}</span></span>
        <div class="foot">
          <span class="cost">${p.cost_cny ? `¥${escapeHtml(String(p.cost_cny))}` : empty()}</span>
          <span class="meter-line"><span>${r.ok ? '可上架' : r.label}</span>${meter(score)}<span>${score}</span></span>
        </div>
      </div>
    </button>`;
  }).join('')}</div>`;
  $('list').querySelectorAll('[data-open]').forEach((btn) => btn.addEventListener('click', () => openProduct(Number(btn.dataset.open))));
  attachThumbFallbacks();
}

function attachThumbFallbacks() {
  $('list').querySelectorAll('img[data-thumb]').forEach((img) => {
    img.addEventListener('error', () => {
      const wrap = img.closest('.pa-thumb, .media');
      if (!wrap) { img.remove(); return; }
      img.remove();
      if (wrap.classList.contains('media')) {
        const box = document.createElement('div');
        box.className = 'empty';
        box.textContent = '图片缺失';
        wrap.appendChild(box);
      } else {
        wrap.classList.add('empty');
        wrap.textContent = '无图';
      }
    });
  });
}

function wireTable(rows) {
  attachThumbFallbacks();
  $('check-all')?.addEventListener('change', (ev) => {
    const checked = ev.target.checked;
    state.selected.clear();
    if (checked) rows.forEach((p) => state.selected.add(Number(p.id)));
    $('list').querySelectorAll('[data-select]').forEach((box) => { box.checked = checked; box.closest('tr').classList.toggle('is-selected', checked); });
    updateBulkBar();
  });
  $('list').querySelectorAll('[data-select]').forEach((box) => box.addEventListener('change', () => {
    const id = Number(box.dataset.select);
    if (box.checked) state.selected.add(id); else state.selected.delete(id);
    box.closest('tr').classList.toggle('is-selected', box.checked);
    updateBulkBar();
  }));
  $('list').querySelectorAll('[data-open]').forEach((btn) => btn.addEventListener('click', () => {
    openProduct(Number(btn.dataset.open), btn.dataset.tab || '');
  }));
  $('list').querySelectorAll('tr[data-row]').forEach((tr) => tr.addEventListener('click', (event) => {
    if (event.target.closest('button, a, input, select, textarea, label, [data-menu]')) return;
    location.href = `/pages/商品编辑.html?id=${tr.dataset.row}`;
  }));
  $('list').querySelectorAll('[data-copy]').forEach((btn) => btn.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(btn.dataset.copy); toast('已复制本地 ID'); }
    catch { toast('复制失败，请手动选中', 'bad'); }
  }));
  $('list').querySelectorAll('[data-expand]').forEach((btn) => btn.addEventListener('click', () => toggleExpand(Number(btn.dataset.expand), btn)));
  $('list').querySelectorAll('[data-menu]').forEach((btn) => btn.addEventListener('click', () => openRowMenu(btn, Number(btn.dataset.menu))));
  $('list').querySelector('[data-sort-toggle]')?.addEventListener('click', () => {
    state.sort = state.sort === 'score_desc' ? 'score_asc' : 'score_desc';
    $('sort').value = state.sort;
    state.page = 1;
    loadList();
  });
  // 恢复已展开的库存单位
  rows.forEach((p) => {
    const cached = state.expanded.get(Number(p.id));
    if (cached?.open && cached.variants) {
      const btn = $('list').querySelector(`[data-expand="${p.id}"]`);
      const box = $(`vexp-${p.id}`);
      if (btn && box) {
        btn.classList.add('open');
        box.innerHTML = variantSubtableHtml(cached.variants, p.id);
        box.hidden = false;
        wireVariantRows(box, p.id);
      }
    }
  });
}

/* ------------------------------------------------------------------ 展开库存单位 */

async function toggleExpand(id, btn) {
  const box = $(`vexp-${id}`);
  if (!box) return;
  if (!box.hidden) {
    box.hidden = true;
    btn.classList.remove('open');
    const cached = state.expanded.get(id);
    if (cached) cached.open = false;
    return;
  }
  btn.classList.add('open');
  btn.disabled = true;
  try {
    const cached = state.expanded.get(id);
    let variants = cached?.variants;
    if (!variants) {
      const { data } = await api(`/api/v1/m2/product?id=${id}`);
      variants = data.variants || [];
      state.expanded.set(id, { open: true, variants });
    }
    box.innerHTML = variantSubtableHtml(variants, id);
    box.hidden = false;
    wireVariantRows(box, id);
  } catch (err) {
    toast(err.message || '读取库存单位失败', 'bad');
    btn.classList.remove('open');
  } finally {
    btn.disabled = false;
  }
}

function variantSubtableHtml(variants, productId) {
  const rows = (variants || []).map((v) => `
    <tr data-vid="${v.id}">
      <td><input data-f="variant_name" value="${escapeHtml(v.variant_name || '')}" placeholder="如 Black" /></td>
      <td><input data-f="merchant_sku" value="${escapeHtml(v.merchant_sku || '')}" placeholder="SKU-BLK" /></td>
      <td class="num" style="width:100px"><input class="num" data-f="stock" type="number" value="${Number(v.stock || 0)}" /></td>
      <td class="num" style="width:110px"><input class="num" data-f="price" value="${escapeHtml(String(v.price ?? ''))}" placeholder="0.00" /></td>
      <td class="num" style="width:110px"><input class="num" data-f="promo_price" value="${escapeHtml(String(v.promo_price ?? ''))}" placeholder="待补" /></td>
      <td style="width:110px"><div class="row-actions"><button class="pa-btn small" type="button" data-vsave="${v.id}">保存</button><button class="pa-btn small ghost danger" type="button" data-vdel="${v.id}">删除</button></div></td>
    </tr>`).join('');
  return `<table class="pa-subtable">
    <thead><tr><th>库存单位</th><th>商家 SKU</th><th class="num">库存</th><th class="num">价格</th><th class="num">促销价</th><th></th></tr></thead>
    <tbody>${rows || `<tr><td colspan="6" style="color:#8a8a8b;padding:10px">没有库存单位；可在抽屉「SKU 变体」里新增。</td></tr>`}
      <tr data-vid="new">
        <td><input data-f="variant_name" placeholder="新增变体名" /></td>
        <td><input data-f="merchant_sku" placeholder="SKU" /></td>
        <td class="num"><input class="num" data-f="stock" type="number" value="0" /></td>
        <td class="num"><input class="num" data-f="price" placeholder="0.00" /></td>
        <td class="num"><input class="num" data-f="promo_price" placeholder="待补" /></td>
        <td><div class="row-actions"><button class="pa-btn small primary" type="button" data-vnew>新增</button></div></td>
      </tr></tbody></table>`;
}

function wireVariantRows(scope, productId) {
  scope.querySelectorAll('[data-vsave]').forEach((btn) => btn.addEventListener('click', async () => {
    const tr = btn.closest('tr');
    try {
      await api('/api/v1/ops/variant_save', { method: 'POST', body: {
        product_id: productId, id: Number(btn.dataset.vsave),
        variant_name: tr.querySelector('[data-f=variant_name]').value,
        merchant_sku: tr.querySelector('[data-f=merchant_sku]').value,
        stock: tr.querySelector('[data-f=stock]').value,
        price: tr.querySelector('[data-f=price]').value,
        promo_price: tr.querySelector('[data-f=promo_price]').value,
      } });
      toast('库存单位已保存');
      state.expanded.delete(productId);
      await loadSummary(); await loadList();
    } catch (err) { toast(err.message || '保存失败', 'bad'); }
  }));
  scope.querySelectorAll('[data-vdel]').forEach((btn) => btn.addEventListener('click', async () => {
    if (!confirm('删除这个库存单位？')) return;
    try {
      await api('/api/v1/ops/variant_delete', { method: 'POST', body: { product_id: productId, id: Number(btn.dataset.vdel) } });
      toast('已删除库存单位');
      state.expanded.delete(productId);
      await loadSummary(); await loadList();
    } catch (err) { toast(err.message || '删除失败', 'bad'); }
  }));
  const newBtn = scope.querySelector('[data-vnew]');
  if (newBtn) newBtn.addEventListener('click', async () => {
    const tr = newBtn.closest('tr');
    try {
      await api('/api/v1/ops/variant_save', { method: 'POST', body: {
        product_id: productId,
        variant_name: tr.querySelector('[data-f=variant_name]').value,
        merchant_sku: tr.querySelector('[data-f=merchant_sku]').value,
        stock: tr.querySelector('[data-f=stock]').value,
        price: tr.querySelector('[data-f=price]').value,
        promo_price: tr.querySelector('[data-f=promo_price]').value,
      } });
      toast('库存单位已新增');
      state.expanded.delete(productId);
      await loadSummary(); await loadList();
    } catch (err) { toast(err.message || '新增失败', 'bad'); }
  });
}

/* ------------------------------------------------------------------ 行菜单 */

function closeRowMenu() {
  document.querySelectorAll('.pa-menu-mask, .pa-menu').forEach((node) => node.remove());
}

function openRowMenu(anchor, id) {
  closeRowMenu();
  const rect = anchor.getBoundingClientRect();
  const mask = document.createElement('div');
  mask.className = 'pa-menu-mask';
  mask.addEventListener('click', closeRowMenu);
  const menu = document.createElement('div');
  menu.className = 'pa-menu';
  menu.style.left = `${Math.max(8, Math.min(rect.right - 158, window.innerWidth - 170))}px`;
  menu.style.top = `${Math.min(rect.bottom + 4, window.innerHeight - 210)}px`;
  menu.innerHTML = `
    <button type="button" data-menu-open="${id}">打开档案</button>
    <button type="button" data-menu-listing="${id}">确认并加入发布队列</button>
    <button type="button" data-menu-export="${id}">导出这条档案</button>
    <div class="sep"></div>
    <button type="button" class="danger" data-menu-archive="${id}">归档这条档案</button>`;
  document.body.appendChild(mask);
  document.body.appendChild(menu);
  menu.querySelector('[data-menu-open]').addEventListener('click', () => { closeRowMenu(); openProduct(id); });
  menu.querySelector('[data-menu-listing]').addEventListener('click', () => { closeRowMenu(); approveProduct(id); });
  menu.querySelector('[data-menu-export]').addEventListener('click', () => {
    closeRowMenu();
    exportCsv({ ids: id }, '这条档案已导出');
  });
  menu.querySelector('[data-menu-archive]').addEventListener('click', async () => {
    closeRowMenu();
    if (!confirm('归档后不在「全部」里显示，可随时恢复。继续？')) return;
    try {
      await api('/api/v1/m2/product_status', { method: 'POST', body: { ids: [id], status: 'archived' } });
      toast('已归档');
      await loadSummary(); await loadList();
    } catch (err) { toast(err.message || '归档失败', 'bad'); }
  });
}

/* ------------------------------------------------------------------ 批量条与分页 */

function updateBulkBar() {
  const bar = $('bulk');
  $('bulk-count').textContent = `已选中 ${state.selected.size} 项`;
  bar.classList.toggle('open', state.selected.size > 0);
  $('bulk-status').value = '';
}

function pagerHtml(total, page, size) {
  const pages = Math.max(1, Math.ceil(total / size));
  const nums = [];
  const max = 5;
  let start = Math.max(1, page - 2);
  let end = Math.min(pages, start + max - 1);
  if (end - start < max - 1) start = Math.max(1, end - max + 1);
  for (let i = start; i <= end; i += 1) nums.push(i);
  return `<span class="total">总行数: ${total}</span>
    <button type="button" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''}>‹</button>
    ${start > 1 ? `<span class="ellipsis">…</span>` : ''}
    ${nums.map((n) => `<button type="button" data-page="${n}" class="${n === page ? 'on' : ''}">${n}</button>`).join('')}
    ${end < pages ? `<span class="ellipsis">…</span>` : ''}
    <button type="button" data-page="${page + 1}" ${page >= pages ? 'disabled' : ''}>›</button>
    <select id="page-size">
      ${[20, 50, 100].map((n) => `<option value="${n}" ${n === size ? 'selected' : ''}>${n}/页</option>`).join('')}
    </select>`;
}

function wirePager() {
  $('pager').querySelectorAll('[data-page]').forEach((btn) => btn.addEventListener('click', () => {
    const next = Number(btn.dataset.page);
    if (!next || next < 1) return;
    if (state.view === 'tiktok') { state.tkPage = next; loadTikTok(); }
    else { state.page = next; loadList(); }
  }));
  $('page-size')?.addEventListener('change', (ev) => {
    state.size = Number(ev.target.value);
    state.page = 1;
    loadList();
  });
}

/* ------------------------------------------------------------------ TikTok 镜像 */

async function loadTikTok() {
  const params = new URLSearchParams({ page: state.tkPage, size: 20 });
  if (state.q) params.set('keyword', state.q);
  const { data, meta } = await api(`/api/v1/ops/tiktok_products?${params}`);
  state.tkTotal = meta.total || 0;
  $('list-meta').textContent = `平台镜像 ${state.tkTotal} 条 · 只读`;
  if (!data.length) {
    $('list').innerHTML = `<div class="pa-empty"><strong>还没有平台镜像</strong>本机不连接 TikTok；学员在「系统」页填自己的店铺凭证后，由平台适配器拉取。这里不伪造平台数据。<div><a class="pa-btn small" href="/pages/系统.html">去连接器</a></div></div>`;
    $('pager').innerHTML = pagerHtml(state.tkTotal, state.tkPage, 20);
    wirePager();
    return;
  }
  $('list').innerHTML = `<div class="pa-table-wrap"><table class="pa-table" style="min-width:860px">
    <colgroup><col style="width:36%"/><col style="width:14%"/><col style="width:8%"/><col style="width:10%"/><col style="width:9%"/><col style="width:12%"/><col style="width:8%"/><col style="width:13%"/></colgroup>
    <thead><tr><th>镜像商品</th><th>店铺</th><th>区域</th><th>状态</th><th class="num">库存</th><th class="num">起价</th><th class="num">SKU</th><th>同步时间</th></tr></thead>
    <tbody>${data.map((r) => `<tr>
      <td class="strong">${escapeHtml(r.title || '—')}<div class="pa-sub">#${r.id} · 本地商品 ${escapeHtml(String(r.product_id ?? '—'))}</div></td>
      <td>${escapeHtml(r.shop_id || '—')}</td>
      <td>${escapeHtml(r.region || '—')}</td>
      <td>${chip(r.status || '—', r.status === 'active' ? 'teal' : '')}</td>
      <td class="num">${escapeHtml(String(r.stock ?? '—'))}</td>
      <td class="num">${escapeHtml(String(r.price_min ?? '—'))}</td>
      <td class="num">${escapeHtml(String(r.sku_count ?? '—'))}</td>
      <td class="pa-sub">${escapeHtml(fmtShort(r.synced_at))}</td>
    </tr>`).join('')}</tbody></table></div>`;
  $('pager').innerHTML = pagerHtml(state.tkTotal, state.tkPage, 20);
  wirePager();
}

/* ------------------------------------------------------------------ 导出 */

async function exportCsv(extra = {}, successText = '') {
  const filters = buildFilters();
  const params = queryString(filters, extra);
  try {
    const { data } = await api(`/api/v1/m2/export_csv?${params}`);
    toast(successText || `已导出 ${data.rows} 行 CSV`);
    window.open(data.url, '_blank');
  } catch (err) {
    toast(err.message || '导出失败', 'bad');
  }
}

/* ------------------------------------------------------------------ 抽屉 */

function openDrawerShell() {
  $('drawer-mask').classList.add('open');
  $('drawer').classList.add('open');
  $('drawer').setAttribute('aria-hidden', 'false');
}

function closeDrawer() {
  $('drawer-mask').classList.remove('open');
  $('drawer').classList.remove('open');
  $('drawer').setAttribute('aria-hidden', 'true');
  state.current = null;
  state.currentId = null;
}

async function openProduct(id, tab = '') {
  openDrawerShell();
  state.currentId = Number(id);
  $('drawer-title').textContent = `商品档案 #${id}`;
  $('drawer-sub').textContent = '';
  $('drawer-status').innerHTML = '';
  $('drawer-body').innerHTML = `<div class="v3-skeleton">读取档案…#${id}</div>`;
  $('drawer-foot').innerHTML = '';
  try {
    const [{ data: p }, { data: extra }] = await Promise.all([
      api(`/api/v1/m2/product?id=${id}`),
      api(`/api/v1/ops/product_extra?id=${id}`),
    ]);
    state.current = { p, extra };
    renderDrawer(p, extra);
    if (tab) {
      setTimeout(() => {
        const block = $(`block-${tab}`);
        if (block) block.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }, 60);
    }
  } catch (err) {
    $('drawer-body').innerHTML = `<div class="pa-note bad">读取失败：${escapeHtml(err.message || '未知错误')}</div>`;
  }
}

function quickStats(p) {
  const score = Number(p.completeness?.score || 0);
  return `<div class="pa-quick">
    <div class="q"><div class="k">完整度</div><div class="v">${score}<small style="font-size:11px;font-weight:400">%</small></div><div class="s">${escapeHtml(p.completeness?.template_label || '')} ${p.completeness?.covered || 0}/${p.completeness?.required_total || 0}</div></div>
    <div class="q"><div class="k">素材图</div><div class="v">${p.image_count || 0}</div><div class="s">主图 / 角度 / 场景</div></div>
    <div class="q"><div class="k">SKU 变体</div><div class="v">${(p.variants || []).length}</div><div class="s">上架最多取 3 个</div></div>
    <div class="q"><div class="k">最近 Listing</div><div class="v" style="font-size:15px">${state.current?.extra?.latest_listing ? `#${state.current.extra.latest_listing.id}` : '—'}</div><div class="s">${escapeHtml(state.current?.extra?.latest_listing?.status || '未建上架表')}</div></div>
  </div>`;
}

function completenessBlock(p) {
  const rules = p.completeness?.required || [];
  const missing = p.completeness?.missing || [];
  const labels = p.completeness?.missing_labels || [];
  return `<section class="pa-block" id="block-completeness">
    <div class="pa-block-head"><h4>档案完整度 <span class="pa-tag teal">按类目必填项</span></h4><span class="pa-sub">${escapeHtml(p.completeness?.template_label || '')}</span></div>
    <div class="pa-block-body">
      <div class="pa-checklist">${rules.map((key) => {
        const miss = missing.includes(key);
        return `<span class="pa-checkitem ${miss ? 'miss' : ''}">${miss ? '缺' : '✓'} ${escapeHtml(FIELD_LABEL[key] || key)}</span>`;
      }).join('')}</div>
      <p class="pa-sub" style="margin:10px 0 0">${missing.length ? `缺项：${escapeHtml(labels.join('、'))}。缺的字段不以 0 或行业均值代替。` : '必填项齐全。'}</p>
    </div>
  </section>`;
}

function lockedSet(extra) { return new Set(extra.locked_fields || []); }

function categoryOptions(current) {
  const keys = Object.keys(state.summary.by_category || {});
  if (current && !keys.includes(current)) keys.push(current);
  return keys.sort((a, b) => (CATEGORY_LABEL[a] || a).localeCompare(CATEGORY_LABEL[b] || b, 'zh-CN'));
}

function lockLabel(key, locked) {
  const on = locked.has(key);
  return `<label class="lock ${on ? 'on' : ''}"><input type="checkbox" data-lock-field="${escapeHtml(key)}" ${on ? 'checked' : ''}/> <span class="lock-text">${on ? '已锁' : '锁定'}</span></label>`;
}

function fieldInput(name, label, value, locked, lockKey, type = 'text', attrs = '') {
  const on = locked.has(lockKey);
  return `<div class="pa-field">
    <label>${escapeHtml(label)} ${lockLabel(lockKey, locked)}</label>
    <input data-f="${name}" data-lockgroup="${escapeHtml(lockKey)}" type="${type}" value="${escapeHtml(value ?? '')}" placeholder="待补" ${on ? 'disabled' : ''} ${attrs} />
  </div>`;
}

function factsBlock(p, extra) {
  const locked = lockedSet(extra);
  const dims = p.dims || safeJson(p.dims_json) || {};
  const length = dims.length_mm ?? dims.length ?? '';
  const width = dims.width_mm ?? dims.width ?? '';
  const height = dims.height_mm ?? dims.height ?? '';
  const titleEn = p.title_en || fieldValue(p, 'title_en');
  const material = fieldValue(p, 'material');
  const color = fieldValue(p, 'color');
  const brand = fieldValue(p, 'brand');
  const description = fieldValue(p, 'description');
  return `<section class="pa-block" id="block-edit">
    <div class="pa-block-head"><h4>官方事实 <span class="pa-tag">锁定后 AI 不许改</span></h4><span class="pa-sub">改完点底部「保存修改」</span></div>
    <div class="pa-block-body">
      <div class="pa-form">
        ${fieldInput('title', '商品标题 *', p.title, locked, 'title')}
        ${fieldInput('title_en', '英文标题', titleEn, locked, 'title_en')}
        <div class="pa-field">
          <label>类目 ${lockLabel('category_id', locked)}</label>
          <select class="pa-select" data-f="category_id" data-lockgroup="category_id" style="width:100%" ${locked.has('category_id') ? 'disabled' : ''}>
            <option value="">待补</option>
            ${categoryOptions(p.category_id).map((key) => `<option value="${escapeHtml(key)}" ${p.category_id === key ? 'selected' : ''}>${escapeHtml(CATEGORY_LABEL[key] || key)} (${escapeHtml(key)})</option>`).join('')}
          </select>
        </div>
        ${fieldInput('cost_cny', '成本 CNY', p.cost_cny, locked, 'cost_cny', 'text', 'inputmode="decimal"')}
        ${fieldInput('weight_g', '重量 g', p.weight_g, locked, 'weight_g', 'number')}
        <div class="pa-field">
          <label>长宽高（mm） ${lockLabel('dims', locked)}</label>
          <div class="pa-dims">
            <input data-f="dim_length" data-lockgroup="dims" type="number" value="${escapeHtml(String(length))}" placeholder="长" ${locked.has('dims') ? 'disabled' : ''} />
            <input data-f="dim_width" data-lockgroup="dims" type="number" value="${escapeHtml(String(width))}" placeholder="宽" ${locked.has('dims') ? 'disabled' : ''} />
            <input data-f="dim_height" data-lockgroup="dims" type="number" value="${escapeHtml(String(height))}" placeholder="高" ${locked.has('dims') ? 'disabled' : ''} />
          </div>
        </div>
        ${fieldInput('material', '材质', material, locked, 'material')}
        ${fieldInput('color', '颜色', color, locked, 'color')}
        ${fieldInput('brand', '品牌', brand, locked, 'brand')}
        <div class="pa-field">
          <label>上架状态</label>
          <select class="pa-select" data-f="status" style="width:100%">
            ${[['draft', '草稿'], ['enriched', '已补全'], ['ready', '可上架'], ['archived', '已归档']].map(([key, label]) => `<option value="${key}" ${p.status === key ? 'selected' : ''}>${label}</option>`).join('')}
          </select>
        </div>
        <div class="pa-field full">
          <label>描述 ${lockLabel('description', locked)}</label>
          <textarea data-f="description" data-lockgroup="description" placeholder="待补：只写供应商原文或人工核实内容" ${locked.has('description') ? 'disabled' : ''}>${escapeHtml(description || '')}</textarea>
        </div>
      </div>
      <div class="pa-form-foot">
        <span class="hint">保存后写入 product_fields，来源记为 manual、置信度 1.00；被锁定的字段不会被覆盖。改完点抽屉底部「保存修改」。</span>
      </div>
    </div>
  </section>`;
}

function evidenceBlock(p) {
  const fields = Object.entries(p.fields || {});
  return `<section class="pa-block" id="block-evidence">
    <div class="pa-block-head"><h4>字段级证据 <span class="pa-tag teal">${fields.length} 条</span></h4><span class="pa-sub">每个值都能追到来源</span></div>
    <div class="pa-block-body">
      ${fields.length ? `<div class="pa-evidence">${fields.map(([key, item]) => {
        const value = formatFieldValue(item?.value);
        return `<div class="pa-ev">
          <div class="key" title="${escapeHtml(key)}">${escapeHtml(FIELD_LABEL[key] || key)}</div>
          <div class="val">${value}</div>
          <div class="src">${sourceBadge(item?.source)}</div>
          <div class="conf">${confidenceText(item?.confidence)} <button class="pa-link" type="button" data-evidence-key="${escapeHtml(key)}">证据</button></div>
        </div>`;
      }).join('')}</div>` : `<div class="pa-note warn">待补：没有字段级证据。先导入供应商文件或手工补录，不在页面上编参数。</div>`}
    </div>
  </section>`;
}

function formatFieldValue(value) {
  if (value === null || value === undefined || value === '') return empty();
  if (typeof value === 'object') {
    const text = JSON.stringify(value);
    return `<span title="${escapeHtml(text)}">${escapeHtml(text.length > 180 ? `${text.slice(0, 180)}…` : text)}</span>`;
  }
  const text = String(value);
  return `<span title="${escapeHtml(text)}">${escapeHtml(text.length > 220 ? `${text.slice(0, 220)}…` : text)}</span>`;
}

function assetsBlock(p) {
  const imgs = (p.assets || []).filter((a) => a.kind === 'image');
  return `<section class="pa-block" id="block-assets">
    <div class="pa-block-head"><h4>素材图 <span class="pa-tag teal">${imgs.length} 张</span></h4><span class="pa-sub">第一张默认为主图候选</span></div>
    <div class="pa-block-body">${imgs.length ? `<div class="pa-thumbs">${imgs.slice(0, 24).map((a, i) => `
      <div class="pa-thumb-item" data-zoom="${a.id}" title="${escapeHtml(a.path || '')}">
        <img src="${assetUrl(a.id)}" alt="" loading="lazy" />
        <span class="role">${i === 0 ? '主图候选' : `图 ${i + 1}`}</span>
      </div>`).join('')}</div>` : `<div class="pa-note warn">没有素材图。上架前必须有主图；缺图会标「不能上架」。</div>`}</div>
  </section>`;
}

function variantsBlock(p) {
  return `<section class="pa-block" id="block-variants">
    <div class="pa-block-head"><h4>SKU 变体 <span class="pa-tag teal">${(p.variants || []).length} 个</span></h4><span class="pa-sub">逐行可改，上架最多 3 个</span></div>
    <div class="pa-block-body"><div id="drawer-variants"></div></div>
  </section>`;
}

function metricsBlock(extra) {
  const m = extra.metrics_28d || {};
  return `<section class="pa-block" id="block-metrics">
    <div class="pa-block-head"><h4>近 28 天表现</h4><span class="pa-sub">没有数据源就标待补</span></div>
    <div class="pa-block-body">${m.available ? `<div class="pa-quick" style="grid-template-columns:repeat(3,minmax(0,1fr));margin:0">
      <div class="q"><div class="k">浏览</div><div class="v">${m.views}</div><div class="s">近 28 天</div></div>
      <div class="q"><div class="k">订单</div><div class="v">${m.orders}</div><div class="s">近 28 天</div></div>
      <div class="q"><div class="k">GMV</div><div class="v" style="font-size:16px">${escapeHtml(m.gmv)}</div><div class="s">USD</div></div>
    </div>` : `<div class="pa-note warn">${escapeHtml(m.note || '待补：没有近 28 天数据')}</div>`}</div>
  </section>`;
}

function tiktokBlock(extra) {
  return `<section class="pa-block">
    <div class="pa-block-head"><h4>TikTok 商品镜像 <span class="pa-tag">只读</span></h4><span class="pa-sub">本地镜像不等于平台已上架</span></div>
    <div class="pa-block-body">${extra.tiktok_products?.length ? `<div class="pa-kv">${extra.tiktok_products.map((t) => `<div class="k">${escapeHtml(t.title || t.shop_id)}</div><div class="v">${escapeHtml(String(t.status || '—'))} · 库存 ${t.stock ?? '—'} · ${t.price_min ?? '—'}</div>`).join('')}</div>` : `<p class="pa-sub" style="margin:0">${escapeHtml(extra.tiktok_mirror_note || '待补：本机未接入 TikTok，未拉取平台镜像。')}</p>`}</div>
  </section>`;
}

function filesBlock(extra) {
  return `<section class="pa-block" id="block-files">
    <div class="pa-block-head"><h4>源文件 <span class="pa-tag teal">${extra.source_files?.length || 0}</span></h4><span class="pa-sub">原始 XLSX / PDF / HTML 留档</span></div>
    <div class="pa-block-body">${extra.source_files?.length ? `<div class="pa-evidence">${extra.source_files.map((f) => `<div class="pa-ev" style="grid-template-columns:1fr 90px 70px">
      <div class="val">${escapeHtml((f.path || '').split('/').pop())}</div>
      <div class="src">${escapeHtml(f.kind || '')}</div>
      <div class="conf"><a class="pa-link" href="${assetUrl(f.id)}" target="_blank">打开</a></div>
    </div>`).join('')}</div>` : `<p class="pa-sub" style="margin:0">待补：没有保留原始源文件；导入资料包时再落盘。</p>`}</div>
  </section>`;
}

function creativeBlock(p) {
  return `<section class="pa-block">
    <div class="pa-block-head"><h4>创意会话与红线</h4><span class="pa-sub">按「商品 × 账号」一条线程</span></div>
    <div class="pa-block-body">
      <div class="pa-kv">
        <div class="k">图片工作台</div><div class="v"><a class="pa-link" href="/pages/图文工作台.html?product_id=${p.id}">去图片工作台 →</a></div>
        <div class="k">美图工作室</div><div class="v"><a class="pa-link" href="/pages/美图工作室.html?product_id=${p.id}">选这个商品做套图/视频 →</a></div>
        <div class="k">视频生产线</div><div class="v"><a class="pa-link" href="/pages/视频工作台.html?product_id=${p.id}">去视频工作台 →</a></div>
        <div class="k">合规字段</div><div class="v">${Object.keys(p.fields || {}).filter((k) => k.startsWith('compliance')).join(' / ') || empty('无')}</div>
        <div class="k">版权/授权</div><div class="v">${state.current?.extra?.source_files?.length ? '来源文件已留档' : empty('待补')}</div>
      </div>
    </div>
  </section>`;
}

function renderDrawer(p, extra) {
  const meta = displayStatus(p);
  const r = readinessOf(p);
  $('drawer-title').textContent = p.title || `商品 #${p.id}`;
  $('drawer-sub').innerHTML = `本地 ID ${p.id} · ${escapeHtml(SOURCE_LABEL[p.source_type] || p.source_type || '—')} ${escapeHtml(p.source_ref || '')} · ${escapeHtml(p.category_path || CATEGORY_LABEL[p.category_id] || p.category_id || '类目待补')} · 更新 ${escapeHtml(fmtShort(p.updated_at))}`;
  $('drawer-status').innerHTML = `<span class="pa-tag ${r.ok ? 'teal' : r.level === 'bad' ? 'red' : 'amber'}">${escapeHtml(meta.label)}</span>`;

  $('drawer-body').innerHTML = `
    ${quickStats(p)}
    ${r.ok ? `<div class="pa-note ok" style="margin-bottom:14px">必填项齐全、有主图。点「确认并加入发布队列」，队列会按节奏自动上传（当前沙箱）。</div>` : `<div class="pa-note warn" style="margin-bottom:14px">还没有真正可上架：${escapeHtml(r.issues.map((x) => x.label).join('、'))}。缺的字段不补默认值。</div>`}
    ${completenessBlock(p)}
    ${factsBlock(p, extra)}
    ${evidenceBlock(p)}
    ${assetsBlock(p)}
    ${variantsBlock(p)}
    ${metricsBlock(extra)}
    ${tiktokBlock(extra)}
    ${filesBlock(extra)}
    ${creativeBlock(p)}`;

  const box = $('drawer-variants');
  if (box) {
    box.innerHTML = `<table class="pa-variant-table">
      <thead><tr><th>变体名</th><th>商家 SKU</th><th class="num">库存</th><th class="num">价格</th><th class="num">促销价</th><th></th></tr></thead>
      <tbody>${(p.variants || []).map((v) => `<tr data-vid="${v.id}">
        <td><input data-f="variant_name" value="${escapeHtml(v.variant_name || '')}" /></td>
        <td><input data-f="merchant_sku" value="${escapeHtml(v.merchant_sku || '')}" /></td>
        <td class="num"><input class="num" data-f="stock" type="number" value="${Number(v.stock || 0)}" /></td>
        <td class="num"><input class="num" data-f="price" value="${escapeHtml(String(v.price ?? ''))}" /></td>
        <td class="num"><input class="num" data-f="promo_price" value="${escapeHtml(String(v.promo_price ?? ''))}" /></td>
        <td><div class="row-actions"><button class="pa-btn small" type="button" data-vsave="${v.id}">保存</button><button class="pa-btn small ghost danger" type="button" data-vdel="${v.id}">删除</button></div></td>
      </tr>`).join('')}
      <tr data-vid="new">
        <td><input data-f="variant_name" placeholder="如 Black" /></td>
        <td><input data-f="merchant_sku" placeholder="SKU-BLK" /></td>
        <td class="num"><input class="num" data-f="stock" type="number" value="0" /></td>
        <td class="num"><input class="num" data-f="price" placeholder="0.00" /></td>
        <td class="num"><input class="num" data-f="promo_price" placeholder="待补" /></td>
        <td><div class="row-actions"><button class="pa-btn small primary" type="button" data-vnew>新增</button></div></td>
      </tr></tbody></table>`;
    wireVariantRows(box, p.id);
  }

  $('drawer-foot').innerHTML = `
    <button class="pa-btn ghost" id="drawer-refresh" type="button">刷新</button>
    <a class="pa-btn ghost" href="/pages/商品详情.html?id=${p.id}">旧详情页</a>
    <button class="pa-btn ghost" id="btn-save-facts" type="button">保存修改</button>
    <button class="pa-btn primary" id="btn-approve" type="button">确认并加入发布队列</button>`;

  $('drawer-refresh').addEventListener('click', () => openProduct(p.id));
  $('btn-approve').addEventListener('click', () => approveProduct(p.id));
  $('drawer-foot').querySelector('#btn-save-facts').addEventListener('click', () => saveFacts(p, extra));
  const inlineSave = $('drawer-body').querySelector('#btn-save-facts');
  if (inlineSave) inlineSave.addEventListener('click', () => saveFacts(p, extra));

  $('drawer-body').querySelectorAll('[data-lock-field]').forEach((boxEl) => boxEl.addEventListener('change', async () => {
    const key = boxEl.dataset.lockField;
    try {
      await api('/api/v1/ops/product_lock', { method: 'POST', body: { product_id: p.id, fields: [key], locked: boxEl.checked } });
      toast(boxEl.checked ? '已锁定该字段' : '已解锁');
      const lockedNow = lockedSet(extra);
      if (boxEl.checked) lockedNow.add(key); else lockedNow.delete(key);
      extra.locked_fields = [...lockedNow];
      $('drawer-body').querySelectorAll(`[data-lockgroup="${key}"]`).forEach((input) => { input.disabled = boxEl.checked; });
      const label = boxEl.closest('label');
      if (label) { label.classList.toggle('on', boxEl.checked); const text = label.querySelector('.lock-text'); if (text) text.textContent = boxEl.checked ? '已锁' : '锁定'; }
    } catch (err) { toast(err.message || '锁定失败', 'bad'); boxEl.checked = !boxEl.checked; }
  }));

  $('drawer-body').querySelectorAll('[data-zoom]').forEach((node) => node.addEventListener('click', () => showImage(assetUrl(node.dataset.zoom), p.title)));
  $('drawer-body').querySelectorAll('[data-evidence-key]').forEach((btn) => btn.addEventListener('click', () => showEvidence(p, btn.dataset.evidenceKey)));
}

function safeJson(text) {
  if (!text || typeof text !== 'string') return {};
  try { return JSON.parse(text); } catch { return {}; }
}

function saveFacts(p, extra) {
  const locked = lockedSet(extra);
  const get = (name) => $('drawer-body').querySelector(`[data-f="${name}"]`)?.value?.trim() ?? '';
  const norm = (value) => String(value ?? '').trim();
  const dims = p.dims || safeJson(p.dims_json) || {};
  const original = {
    title: p.title || '',
    title_en: p.title_en || fieldValue(p, 'title_en'),
    category_id: p.category_id || '',
    cost_cny: p.cost_cny || '',
    weight_g: p.weight_g ?? '',
    dim_length: dims.length_mm ?? dims.length ?? '',
    dim_width: dims.width_mm ?? dims.width ?? '',
    dim_height: dims.height_mm ?? dims.height ?? '',
    material: fieldValue(p, 'material'),
    color: fieldValue(p, 'color'),
    brand: fieldValue(p, 'brand'),
    description: fieldValue(p, 'description'),
    status: p.status,
  };
  const patch = {};
  const fields = {};
  if (!locked.has('title') && get('title') !== norm(original.title)) patch.title = get('title');
  if (!locked.has('category_id') && get('category_id') !== norm(original.category_id)) patch.category_id = get('category_id');
  if (!locked.has('cost_cny') && get('cost_cny') !== norm(original.cost_cny)) patch.cost_cny = get('cost_cny') || null;
  if (!locked.has('weight_g') && get('weight_g') !== norm(original.weight_g)) patch.weight_g = get('weight_g') || null;
  if (!locked.has('dims')) {
    const l = get('dim_length'), w = get('dim_width'), h = get('dim_height');
    if (l && w && h && (l !== norm(original.dim_length) || w !== norm(original.dim_width) || h !== norm(original.dim_height))) {
      patch.dims = { length: Number(l), width: Number(w), height: Number(h), unit: 'mm' };
    }
  }
  if (!locked.has('title_en') && get('title_en') !== norm(original.title_en)) fields.title_en = get('title_en');
  if (!locked.has('material') && get('material') !== norm(original.material)) fields.material = get('material');
  if (!locked.has('color') && get('color') !== norm(original.color)) fields.color = get('color');
  if (!locked.has('brand') && get('brand') !== norm(original.brand)) fields.brand = get('brand');
  if (!locked.has('description') && get('description') !== norm(original.description)) fields.description = get('description');
  const status = $('drawer-body').querySelector('[data-f="status"]')?.value;
  if (status && status !== p.status) patch.status = status;

  if (!Object.keys(patch).length && !Object.keys(fields).length) { toast('没有改动'); return; }
  if (patch.title === '') { toast('标题不能为空', 'bad'); return; }
  const btn = $('drawer-foot').querySelector('#btn-save-facts');
  if (btn) btn.disabled = true;
  api('/api/v1/m2/product_update', { method: 'POST', body: { id: p.id, patch, fields, note: '商品档案页人工编辑' } })
    .then(async () => {
      toast('已保存，字段来源记为 manual');
      await openProduct(p.id);
      await loadSummary();
      await loadList();
    })
    .catch((err) => toast(err.message || '保存失败', 'bad'))
    .finally(() => { if (btn) btn.disabled = false; });
}

/* ------------------------------------------------------------------ 确认并加入发布队列 */

async function approveProduct(id) {
  try {
    const res = await api('/api/v1/m3/publish_queue_approve', { method: 'POST', body: { product_id: id } });
    const d = res.data || {};
    if (d.blocked) {
      showQueueBlocked(d.missing || []);
      toast(`还差 ${(d.missing || []).length} 项，补齐后再确认`, 'warn');
      return;
    }
    if (d.already) {
      toast('这个商品已经在发布队列里了', 'info');
      return;
    }
    toast(`已加入发布队列（队列号 #${d.listing.id}）`, 'ok');
    await loadSummary();
    await loadList();
  } catch (err) {
    toast(err.message || '加入队列失败', 'bad');
  }
}

/* 预检没过：把缺的几项摆出来，告诉用户回哪个页面补 */
function showQueueBlocked(missing) {
  const items = (missing || []).map((m) => `<li><b>${escapeHtml(m.label || m.code || '缺项')}</b>${m.fix ? `<span>${escapeHtml(m.fix)}</span>` : ''}</li>`).join('');
  $('modal-root').innerHTML = `<div class="v3-modal-mask"><div class="v3-modal" style="width:min(560px,94vw)">
    <div class="v3-modal-head"><h3>还不能进队列</h3><button class="pa-btn small ghost" data-close type="button">关闭</button></div>
    <div class="v3-modal-body">
      <p class="pa-sub" style="margin-bottom:10px">这些硬项先补齐（缺的字段不补默认值）：</p>
      <ul class="pa-missing-list">${items || '<li>预检没通过，但没返回明细；重试一次看日志</li>'}</ul>
    </div>
    <div class="v3-modal-foot"><button class="pa-btn" data-close type="button">知道了</button></div>
  </div></div>`;
  $('modal-root').querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => { $('modal-root').innerHTML = ''; }));
  $('modal-root').querySelector('.v3-modal-mask').addEventListener('click', (ev) => {
    if (ev.target.classList.contains('v3-modal-mask')) $('modal-root').innerHTML = '';
  });
}

/* ------------------------------------------------------------------ 图片 / 证据弹层 */

function showImage(url, title) {
  $('modal-root').innerHTML = `<div class="v3-modal-mask"><div class="v3-modal" style="width:min(900px,94vw)">
    <div class="v3-modal-head"><h3>${escapeHtml(title || '图片')}</h3><button class="pa-btn small ghost" data-close type="button">关闭</button></div>
    <div class="v3-modal-body"><img src="${url}" style="max-width:100%;display:block;margin:0 auto" /></div></div></div>`;
  $('modal-root').querySelector('[data-close]').addEventListener('click', () => { $('modal-root').innerHTML = ''; });
  $('modal-root').querySelector('.v3-modal-mask').addEventListener('click', (ev) => {
    if (ev.target.classList.contains('v3-modal-mask')) $('modal-root').innerHTML = '';
  });
}

function showEvidence(p, key) {
  const item = (p.fields || {})[key] || {};
  const evidence = item.evidence || {};
  $('modal-root').innerHTML = `<div class="v3-modal-mask"><div class="v3-modal" style="width:min(720px,94vw)">
    <div class="v3-modal-head"><h3>字段证据 · ${escapeHtml(FIELD_LABEL[key] || key)}</h3><button class="pa-btn small ghost" data-close type="button">关闭</button></div>
    <div class="v3-modal-body">
      <div class="pa-kv">
        <div class="k">值</div><div class="v">${formatFieldValue(item.value)}</div>
        <div class="k">来源</div><div class="v">${sourceBadge(item.source)}</div>
        <div class="k">置信度</div><div class="v">${confidenceText(item.confidence)}</div>
        <div class="k">更新人</div><div class="v">${escapeHtml(item.updated_by || '—')}</div>
        <div class="k">更新时间</div><div class="v">${escapeHtml(fmtShort(item.updated_at))}</div>
      </div>
      <pre style="margin-top:12px;white-space:pre-wrap;word-break:break-all;font-size:11px;background:#f7f7f7;border:1px solid #eee;border-radius:6px;padding:10px">${escapeHtml(JSON.stringify(evidence, null, 2))}</pre>
    </div></div></div>`;
  $('modal-root').querySelector('[data-close]').addEventListener('click', () => { $('modal-root').innerHTML = ''; });
}

/* ------------------------------------------------------------------ 新建 / 导入 */

function newProductModal() {
  $('modal-root').innerHTML = `<div class="v3-modal-mask"><div class="v3-modal">
    <div class="v3-modal-head"><h3>新建商品档案</h3><button class="pa-btn small ghost" data-close type="button">关闭</button></div>
    <div class="v3-modal-body">
      <div class="pa-form">
        <div class="pa-field full"><label>标题 *</label><input id="np-title" placeholder="中文标题；英文另填 title_en" /></div>
        <div class="pa-field"><label>来源</label><select class="pa-select" id="np-source" style="width:100%"><option value="manual">手工</option><option value="1688">1688</option><option value="own">自有</option><option value="erp">ERP</option></select></div>
        <div class="pa-field"><label>来源编号</label><input id="np-ref" placeholder="offer id / 内部编号" /></div>
        <div class="pa-field"><label>成本 CNY</label><input id="np-cost" placeholder="0.00" inputmode="decimal" /></div>
        <div class="pa-field"><label>重量 g</label><input id="np-weight" type="number" placeholder="0" /></div>
        <div class="pa-field"><label>类目</label><input id="np-cat" placeholder="如 pet_bed" /></div>
      </div>
      <p class="pa-sub" style="margin-top:12px">缺的字段先留空，后面在档案里补；不拿行业均值填。</p>
    </div>
    <div class="v3-modal-foot"><button class="pa-btn ghost" data-close type="button">取消</button><button class="pa-btn primary" id="np-save" type="button">建档</button></div>
  </div></div>`;
  const close = () => { $('modal-root').innerHTML = ''; };
  $('modal-root').querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', close));
  $('np-save').addEventListener('click', async () => {
    const title = $('np-title').value.trim();
    if (!title) { toast('标题不能为空', 'bad'); return; }
    try {
      const res = await api('/api/v1/m2/product_create', { method: 'POST', body: {
        title, source_type: $('np-source').value, source_ref: $('np-ref').value.trim(),
        cost_cny: $('np-cost').value.trim() || null, weight_g: $('np-weight').value.trim() || null,
        category_id: $('np-cat').value.trim() || null,
      } });
      toast(`已建档 #${res.data.id}`); close();
      await loadSummary(); await loadList();
    } catch (err) { toast(err.message || '建档失败', 'bad'); }
  });
}

/* TikTok 商城商品页一键导入：粘贴链接 → 读公开页 → 预览字段来源 → 建档（字段+图片+SKU） */
async function ttsImportModal(prefill = '') {
  $('modal-root').innerHTML = `<div class="v3-modal-mask"><div class="v3-modal pa-import-modal" style="width:min(1000px,96vw)">
    <div class="v3-modal-head"><h3>从 TikTok 商城导入 <span class="pa-tag teal">公开商品页</span></h3><button class="pa-btn small ghost" data-close type="button">关闭</button></div>
    <div class="v3-modal-body">
      <div class="pa-note info" style="margin-bottom:12px">一次粘贴一条商品详情链接（shop.tiktok.com/&lt;地区&gt;/pdp/…）。只读公开页面：拿到的字段照原样写，拿不到的标「待补」，不估成本、不补重量、不编类目。</div>
      <div style="display:flex;gap:8px">
        <input class="pa-select" id="tts-url" style="flex:1;min-width:0" placeholder="https://shop.tiktok.com/us/pdp/xxx-1234567890123456789" value="${escapeHtml(prefill)}" />
        <button class="pa-btn primary" id="tts-preview" type="button">读取商品页</button>
      </div>
      <div id="tts-result" style="margin-top:14px"><div class="pa-sub">还没读取。读完先核对字段，确认了才建档。</div></div>
    </div>
    <div class="v3-modal-foot">
      <button class="pa-btn ghost" data-close type="button">取消</button>
      <button class="pa-btn primary" id="tts-commit" type="button" disabled>建档到商品档案</button>
    </div></div></div>`;

  const close = () => { $('modal-root').innerHTML = ''; };
  $('modal-root').querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', close));

  let preview = null;

  const render = (d) => {
    preview = d;
    const price = d.price || {};
    const shop = d.shop || {};
    const counts = d.counts || {};
    const images = (d.images || []).slice(0, 8);
    const skus = (d.skus || []).slice(0, 8);
    const missing = d.missing_labels || [];
    const fieldsRows = (d.fields || []).map((f) => `<tr><td>${escapeHtml(FIELD_LABEL[f.key] || f.key)}</td><td>${escapeHtml(String(f.value).slice(0, 60))}${String(f.value).length > 60 ? '…' : ''}</td><td>${escapeHtml(SRC_LABEL[f.source] || f.source)}</td><td class="mono">${escapeHtml(String(f.confidence ?? ''))}</td></tr>`).join('');
    const exists = d.exists;
    $('tts-result').innerHTML = `
      <div style="padding:14px;border:1px solid var(--line);border-radius:var(--r-sm);background:#fffdf8">
        <div style="display:flex;gap:14px;align-items:flex-start">
          <div style="flex:1;min-width:0">
            <div class="pa-title" style="font-size:15px;font-weight:600;line-height:1.45">${escapeHtml(d.title || '（页面没给标题）')}</div>
            <div class="pa-sub" style="margin-top:6px">${escapeHtml(shop.name || '店铺待补')} · ${escapeHtml(d.category_path || '类目待补')} · ${escapeHtml(price.currency || '')} ${escapeHtml(price.text || '')}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">
              ${chip(`图片 ${counts.images || 0}`, 'teal')}${chip(`SKU ${counts.skus || 0}`, 'teal')}${chip(`字段 ${counts.fields || 0}`, 'teal')}${d.sold_count != null ? chip(`销量 ${d.sold_count}`, '') : ''}${d.rating != null ? chip(`评分 ${d.rating} (${d.review_count ?? '—'})`, '') : ''}
            </div>
          </div>
        </div>
        ${exists ? `<div class="pa-note warn" style="margin-top:12px">这个商品已在档案里：#${exists.id}「${escapeHtml(exists.title)}」（${escapeHtml(exists.status)}）。不会重复建第二条。</div>` : ''}
        ${images.length ? `<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">${images.map((img, i) => `<a href="${escapeHtml(img.url)}" target="_blank" rel="noopener"><img src="${escapeHtml(img.url)}" alt="图 ${i + 1}" style="width:76px;height:76px;object-fit:cover;border-radius:6px;border:1px solid var(--line)" /></a>`).join('')}</div>` : ''}
        ${missing.length ? `<div class="pa-note warn" style="margin-top:12px">待补：${escapeHtml(missing.join('、'))}。这些页面没给，档案里留空，不猜值。</div>` : `<div class="pa-note ok" style="margin-top:12px">模板必填项都已拿到。</div>`}
        ${skus.length ? `<div class="pa-table-wrap" style="margin-top:12px"><table class="pa-table" style="min-width:520px"><thead><tr><th>SKU 规格</th><th>库存</th><th>现价</th><th>原价</th></tr></thead><tbody>${skus.map((s) => `<tr><td>${escapeHtml(s.variant_name || '—')}</td><td class="mono">${s.stock ?? '待补'}</td><td class="mono">${escapeHtml(s.price || '待补')}</td><td class="mono">${escapeHtml(s.origin_price || '待补')}</td></tr>`).join('')}${d.skus.length > skus.length ? `<tr><td colspan="4" class="pa-sub">还有 ${d.skus.length - skus.length} 个 SKU，建档后在商品详情里看全</td></tr>` : ''}</tbody></table></div>` : ''}
        ${fieldsRows ? `<details style="margin-top:12px"><summary class="pa-sub" style="cursor:pointer">字段来源（${d.fields.length} 项，点开核对）</summary><div class="pa-table-wrap" style="margin-top:8px"><table class="pa-table" style="min-width:520px"><thead><tr><th>字段</th><th>页面原值</th><th>来源</th><th>置信度</th></tr></thead><tbody>${fieldsRows}</tbody></table></div></details>` : ''}
      </div>`;
    const commit = $('tts-commit');
    commit.disabled = false;
    commit.textContent = exists ? `打开已有档案 #${exists.id}` : '建档到商品档案';
  };

  const readUrl = async () => {
    const url = ($('tts-url').value || '').trim();
    if (!url) { toast('先粘贴商品链接', 'bad'); return; }
    const btn = $('tts-preview');
    btn.disabled = true;
    btn.textContent = '读取中…';
    $('tts-result').innerHTML = '<div class="v3-skeleton">抓商品页、解析字段…</div>';
    try {
      const res = await api('/api/v1/tts/preview', { method: 'POST', body: { url } });
      render(res.data);
      toast('已读取商品页，核对后再建档');
    } catch (err) {
      $('tts-result').innerHTML = `<div class="pa-note bad">${escapeHtml(err.message || '读取失败')}${err.hint ? `<div class="pa-sub" style="margin-top:6px">${escapeHtml(err.hint)}</div>` : ''}</div>`;
      $('tts-commit').disabled = true;
    } finally {
      btn.disabled = false;
      btn.textContent = '读取商品页';
    }
  };

  $('tts-preview').addEventListener('click', readUrl);
  $('tts-url').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') readUrl(); });
  $('tts-commit').addEventListener('click', async () => {
    if (!preview) return;
    if (preview.exists) {
      close();
      await loadSummary(); await loadList();
      openProduct(preview.exists.id);
      return;
    }
    const btn = $('tts-commit');
    btn.disabled = true;
    btn.textContent = '下载图片、写入档案…';
    try {
      const res = await api('/api/v1/tts/import', { method: 'POST', body: { url: preview.url, download_images: true } });
      const r = res.data;
      toast(r.already ? r.message : `已建档 #${r.product_id}：${r.fields} 字段 · ${r.variants} SKU · ${r.images} 张图`);
      if (r.warnings && r.warnings.length) toast(r.warnings[0], 'warn');
      close();
      await loadSummary();
      await loadList();
      if (r.product_id) openProduct(r.product_id);
    } catch (err) {
      toast(err.message || '建档失败', 'bad');
      btn.disabled = false;
      btn.textContent = '建档到商品档案';
    }
  });

  setTimeout(() => $('tts-url')?.focus(), 60);
}

async function importPackageModal() {
  $('modal-root').innerHTML = `<div class="v3-modal-mask"><div class="v3-modal" style="width:min(920px,94vw)">
    <div class="v3-modal-head"><h3>导入资料包</h3><button class="pa-btn small ghost" data-close type="button">关闭</button></div>
    <div class="v3-modal-body"><div class="v3-skeleton">扫描 data/import_inbox …</div></div></div></div>`;
  $('modal-root').querySelector('[data-close]').addEventListener('click', () => { $('modal-root').innerHTML = ''; });
  let scan;
  try {
    scan = (await api('/api/v1/ops/import_scan')).data;
  } catch (err) {
    $('modal-root').querySelector('.v3-modal-body').innerHTML = `<div class="pa-note bad">${escapeHtml(err.message || '扫描失败')}</div>`;
    return;
  }
  const groups = scan.groups || [];
  $('modal-root').innerHTML = `<div class="v3-modal-mask"><div class="v3-modal" style="width:min(920px,94vw)">
    <div class="v3-modal-head"><h3>导入资料包 <span class="pa-tag teal">${scan.ready} 对可建</span></h3><button class="pa-btn small ghost" data-close type="button">关闭</button></div>
    <div class="v3-modal-body">
      <div class="pa-note info" style="margin-bottom:12px">目录：${escapeHtml(scan.folder)} · 同目录同文件名主干配对（图 + xlsx/csv/pdf/html）。只复制归档，不解析内容、不改文件。</div>
      ${groups.length ? `<div class="pa-table-wrap"><table class="pa-table" style="min-width:760px">
        <thead><tr><th style="width:40px">选</th><th>文件名主干</th><th>图片</th><th>资料</th><th>状态</th><th>建档标题</th></tr></thead>
        <tbody>${groups.map((g) => `<tr>
          <td><input type="checkbox" data-pick="${escapeHtml(g.stem)}" ${g.status === 'ready' ? 'checked' : 'disabled'} /></td>
          <td>${escapeHtml(g.stem)}</td>
          <td>${g.images.length} 张<div class="pa-sub">${escapeHtml(g.images.map((x) => x.name).join(', ').slice(0, 80))}</div></td>
          <td>${g.infos.length} 份<div class="pa-sub">${escapeHtml(g.infos.map((x) => x.name).join(', ').slice(0, 80))}</div></td>
          <td>${g.status === 'ready' ? chip('成对', 'teal') : chip(g.status_label, 'amber')}</td>
          <td><input class="pa-select" style="width:100%" data-title="${escapeHtml(g.stem)}" value="${escapeHtml(g.stem)}" ${g.status === 'ready' ? '' : 'disabled'} /></td>
        </tr>`).join('')}</tbody></table></div>` : `<div class="pa-empty">目录里还没有成对资料。把 image + information 放进 ${escapeHtml(scan.folder)} 后点「重新扫描」。</div>`}
      <p class="pa-sub" style="margin-top:10px">建档后状态为「草稿」，只保留来源文件和图片；标题、成本、重量等字段仍需人工核对，不拿文件名当事实。</p>
    </div>
    <div class="v3-modal-foot">
      <button class="pa-btn ghost" id="import-rescan" type="button">重新扫描</button>
      <button class="pa-btn ghost" data-close type="button">取消</button>
      <button class="pa-btn primary" id="import-create" type="button" ${scan.ready ? '' : 'disabled'}>建档选中项</button>
    </div></div></div>`;
  const close = () => { $('modal-root').innerHTML = ''; };
  $('modal-root').querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', close));
  $('import-rescan').addEventListener('click', importPackageModal);
  $('import-create').addEventListener('click', async () => {
    const picks = [...$('modal-root').querySelectorAll('[data-pick]:checked')].map((b) => {
      const input = [...$('modal-root').querySelectorAll('[data-title]')].find((el) => el.dataset.title === b.dataset.pick);
      return { stem: b.dataset.pick, title: (input && input.value.trim()) || b.dataset.pick };
    });
    if (!picks.length) { toast('至少选一对', 'bad'); return; }
    const btn = $('import-create');
    btn.disabled = true;
    let done = 0; const fails = [];
    for (const item of picks) {
      try { await api('/api/v1/ops/import_create', { method: 'POST', body: item }); done += 1; }
      catch (err) { fails.push(`${item.stem}: ${err.message}`); }
    }
    toast(`已建档 ${done} 条${fails.length ? ` · 失败 ${fails.length}` : ''}`, fails.length ? 'warn' : '');
    close();
    await loadSummary(); await loadList();
    if (fails.length) console.warn(fails);
  });
}

function setView(view) {
  state.view = view;
  state.page = 1;
  state.tkPage = 1;
  document.querySelectorAll('#top-tabs button').forEach((b) => {
    b.classList.toggle('on', b.dataset.view === (view === 'tiktok' ? 'tiktok' : 'table'));
  });
  document.querySelectorAll('#view-toggle button').forEach((b) => {
    b.classList.toggle('on', b.dataset.view === view);
  });
  if (view === 'tiktok') $('list').innerHTML = '';
  loadList();
}
/* ------------------------------------------------------------------ 静态事件 */

function wireStatic() {
  const helpBtn = $('btn-help');
  const help = $('help-pop');
  if (helpBtn && help) {
    const setHelp = (open) => {
      help.hidden = !open;
      helpBtn.setAttribute('aria-expanded', String(open));
    };
    helpBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      setHelp(help.hidden);
    });
    help.addEventListener('click', (ev) => ev.stopPropagation());
    document.addEventListener('click', () => { if (!help.hidden) setHelp(false); });
    document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && !help.hidden) setHelp(false); });
  }

  const topTabs = $('top-tabs');
  if (topTabs) {
    topTabs.querySelectorAll('button').forEach((btn) => btn.addEventListener('click', () => {
      setView(btn.dataset.view);
    }));
  }
  $('view-toggle').querySelectorAll('button').forEach((btn) => btn.addEventListener('click', () => {
    setView(btn.dataset.view);
  }));

  let searchTimer = null;
  $('q').addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = $('q').value.trim();
      state.page = 1;
      loadList();
    }, 320);
  });
  $('q').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') { clearTimeout(searchTimer); state.q = $('q').value.trim(); state.page = 1; loadList(); }
  });
  $('category').addEventListener('change', () => { state.category = $('category').value; state.page = 1; loadList(); });
  $('score').addEventListener('change', () => { state.score = $('score').value; state.page = 1; loadList(); });
  $('sort').addEventListener('change', () => { state.sort = $('sort').value; state.page = 1; loadList(); });
  $('chip-no-image').addEventListener('click', () => {
    state.noImage = !state.noImage; state.page = 1;
    $('chip-no-image').classList.toggle('on', state.noImage);
    loadList();
  });
  $('chip-attention').addEventListener('click', () => {
    state.attention = !state.attention; state.page = 1;
    $('chip-attention').classList.toggle('on', state.attention);
    loadList();
  });

  $('btn-new').addEventListener('click', newProductModal);
  $('btn-import').addEventListener('click', importPackageModal);
  $('btn-tts-import')?.addEventListener('click', () => ttsImportModal());
  $('btn-export').addEventListener('click', () => exportCsv());
  $('btn-sync')?.addEventListener('click', () => {
    toast('TikTok Shop API 尚未接入；当前不伪造同步结果。', 'warn');
  });
  $('btn-refresh').addEventListener('click', async () => {
    try {
      await loadSummary();
      syncToolbar();
      await loadList();
      toast('已刷新本地档案');
    } catch (err) { toast(err.message || '刷新失败', 'bad'); }
  });
  $('drawer-close').addEventListener('click', closeDrawer);
  $('drawer-mask').addEventListener('click', closeDrawer);
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') { closeDrawer(); closeRowMenu(); } });

  $('bulk-apply').addEventListener('click', async () => {
    const status = $('bulk-status').value;
    if (!status) { toast('先选一个目标状态', 'bad'); return; }
    if (!state.selected.size) return;
    try {
      await api('/api/v1/m2/product_status', { method: 'POST', body: { ids: [...state.selected], status } });
      toast(`已把 ${state.selected.size} 条改为「${STATUS[status]?.[0] || status}」`);
      state.selected.clear();
      await loadSummary(); await loadList();
    } catch (err) { toast(err.message || '批量改状态失败', 'bad'); }
  });
  $('bulk-export').addEventListener('click', () => {
    if (!state.selected.size) return;
    exportCsv({ ids: [...state.selected].join(',') }, `已导出 ${state.selected.size} 条选中档案`);
  });
  $('bulk-cancel').addEventListener('click', () => {
    state.selected.clear();
    $('list').querySelectorAll('[data-select]').forEach((box) => { box.checked = false; box.closest('tr')?.classList.remove('is-selected'); });
    const all = $('check-all'); if (all) all.checked = false;
    updateBulkBar();
  });
}

/* ------------------------------------------------------------------ 启动 */

async function bootstrap() {
  wireStatic();
  try {
    await loadSummary();
    syncToolbar();
    await loadList();
    const pid = new URLSearchParams(location.search).get('product_id');
    if (pid) openProduct(Number(pid));
  } catch (err) {
    $('list').innerHTML = `<div class="pa-note bad" style="margin:16px">加载失败：${escapeHtml(err.message || '未知错误')}</div>`;
    toast(err.message || '加载失败', 'bad');
  }
}

bootstrap();
