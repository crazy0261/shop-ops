import { api, toast, fmtTime, escapeHtml } from '/app.js';
import '/nav.js';

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
const params = new URLSearchParams(location.search);
const productId = Number(params.get('id'));
let current = null;
let activeImage = 0;
let newVariantSeq = 0;

const STATUS_LABEL = {
  draft: '草稿', enriched: '已补全', ready: '可上架', locked: '已锁定',
  listed: '已上架', archived: '已归档',
};
const SOURCE_LABEL = {
  manual: '手填', own: '自有', import: '导入', '1688': '1688', erp: 'ERP', ai: 'AI', missing: '缺失',
  tiktok_shop: 'TikTok商城', pod: 'POD',
};

function field(key) {
  const value = (current?.fields || {})[key]?.value;
  return value === null || value === undefined ? '' : String(value);
}

function productValue(key) {
  const value = current?.[key];
  return value === null || value === undefined ? '' : String(value);
}

function images() {
  return (current?.assets || []).filter((asset) => asset.kind === 'image');
}

function assetUrl(id) {
  return `/api/v1/m2/asset?id=${Number(id)}`;
}

function short(value, size = 120) {
  const text = String(value ?? '').trim();
  if (!text) return '待补';
  return text.length > size ? `${text.slice(0, size)}…` : text;
}

function setInput(selector, value) {
  const node = $(selector);
  if (node) node.value = value ?? '';
}

function titleCount() {
  const input = $('#pe-title-input');
  const target = $('#pe-title-count');
  if (input && target) target.textContent = `${input.value.length}/255`;
}

function setRadio(name, value) {
  const radios = $$(`input[name="${name}"]`);
  const wanted = String(value ?? '');
  let matched = false;
  radios.forEach((radio) => {
    radio.checked = radio.value === wanted;
    if (radio.checked) matched = true;
  });
  if (!matched) {
    const empty = radios.find((radio) => radio.value === '');
    if (empty) empty.checked = true;
  }
}

function getRadio(name) {
  const checked = $(`input[name="${name}"]:checked`);
  return checked ? checked.value : '';
}

function statusLabel(product) {
  if (product?.is_test) return '样板';
  return STATUS_LABEL[product?.status] || product?.status || '本地';
}

function updateChrome() {
  const p = current;
  if (!p) return;
  $('#pe-head-title').textContent = p.title || '未命名商品';
  $('#pe-preview-title').textContent = p.title || '未命名商品';
  $('#pe-status-pill').textContent = statusLabel(p);
  $('#pe-source-pill').textContent = p.is_test ? '仅版式演示' : (SOURCE_LABEL[p.source_type] || p.source_type || '本地');
  const noticeBadge = $('#pe-notice-badge');
  if (noticeBadge) noticeBadge.textContent = p.is_test ? '样板' : (SOURCE_LABEL[p.source_type] || '本地');
  const quickMode = $('#pe-quick-mode');
  if (quickMode) quickMode.textContent = p.is_test ? '仅版式演示' : (p.source_type === 'tiktok_shop' ? 'TikTok商城导入' : (SOURCE_LABEL[p.source_type] || '本地资料'));
  $('#pe-updated-at').textContent = fmtTime(p.updated_at);
  $('#pe-preview-spec').textContent = field('model') || field('category_path') || '待补';
  const variant = (p.variants || [])[0];
  $('#pe-preview-sku').textContent = variant?.merchant_sku || '待补';
  const stockTotal = (p.variants || []).reduce((sum, item) => sum + Number(item.stock || 0), 0);
  $('#pe-preview-stock').textContent = `${stockTotal} 件`;
  const quickSolid = $('.pe-quick-chip.is-solid');
  if (quickSolid) quickSolid.textContent = p.is_test ? '本地样板' : '本地档案';
  $('.pe-footer-note').textContent = p.is_test ? '本地样板 · 未连接 TikTok 店铺' : '本地档案 · 未连接 TikTok 店铺';
  $('#pe-notice-text').textContent = p.is_test
    ? '这是本地样板商品，不代表真实商品；当前未连接 TikTok 店铺，因此没有线上同步时间、销量或平台状态。'
    : '这是本地商品档案；当前未连接 TikTok 店铺，因此不显示线上同步时间、销量或平台状态。';
  document.title = `${p.title || '编辑商品'} · 商品编辑`;
}

function renderPreview() {
  const list = images();
  const media = $('#pe-preview-media');
  if (!media) return;
  const arrows = `<button class="pe-media-arrow prev" id="pe-prev-image" type="button" aria-label="上一张">‹</button>
    <button class="pe-media-arrow next" id="pe-next-image" type="button" aria-label="下一张">›</button>`;
  if (!list.length) {
    media.innerHTML = `<div class="pe-preview-placeholder">没有图片<br><small>主图待补</small></div>${arrows}<span class="pe-media-count">0/0</span>`;
  } else {
    const safeIndex = Math.min(activeImage, list.length - 1);
    activeImage = Math.max(0, safeIndex);
    const image = list[activeImage];
    media.innerHTML = `<img src="${assetUrl(image.id)}" alt="${escapeHtml(current?.title || '商品预览')}" />
      ${arrows}<span class="pe-media-count">${activeImage + 1}/${list.length}</span>`;
    const img = media.querySelector('img');
    img?.addEventListener('error', () => {
      media.innerHTML = `<div class="pe-preview-placeholder">图片读取失败<br><small>素材可能被移动或外接盘未挂载</small></div>${arrows}<span class="pe-media-count">${activeImage + 1}/${list.length}</span>`;
      wireImageNavigation(list);
    });
  }
  wireImageNavigation(list);
}

function wireImageNavigation(list) {
  $('#pe-prev-image')?.addEventListener('click', () => {
    if (!list.length) return;
    activeImage = (activeImage - 1 + list.length) % list.length;
    renderPreview();
  });
  $('#pe-next-image')?.addEventListener('click', () => {
    if (!list.length) return;
    activeImage = (activeImage + 1) % list.length;
    renderPreview();
  });
}

function thumbHtml(asset, index, label) {
  return `<button class="pe-thumb" type="button" data-image-index="${index}" aria-label="查看图片 ${index + 1}">
    <img src="${assetUrl(asset.id)}" alt="商品图片 ${index + 1}" loading="lazy" />
    <span>${escapeHtml(label)}</span>
  </button>`;
}

function renderThumbs() {
  const list = images();
  const upload = $('#pe-upload-box');
  if (upload) upload.style.display = list.length ? 'none' : '';
  const strips = [$('#pe-thumb-strip'), $('#pe-detail-strip')];
  strips.forEach((strip) => {
    if (!strip) return;
    strip.innerHTML = list.length
      ? list.map((asset, index) => thumbHtml(asset, index, index === 0 ? '主图候选' : `图 ${index + 1}`)).join('')
      : '<div class="pe-empty-inline">还没有图片；当前商品主图待补。</div>';
    strip.querySelectorAll('[data-image-index]').forEach((button) => button.addEventListener('click', () => {
      activeImage = Number(button.dataset.imageIndex) || 0;
      renderPreview();
      $('#pe-preview-media')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }));
  });
}

function populateFields() {
  const p = current;
  if (!p) return;
  setInput('#pe-title-input', p.title || '');
  setInput('#pe-category', field('category_path') || p.category_id || '');
  setInput('#pe-brand', field('brand'));
  setInput('#pe-model', field('model'));
  setInput('#pe-search-terms', field('search_terms'));
  setInput('#pe-material', field('material'));
  setInput('#pe-color', field('color'));
  setInput('#pe-style', field('style'));
  setInput('#pe-title-en', field('title_en') || productValue('title_en'));
  setInput('#pe-source-ref', p.source_ref || '');
  setInput('#pe-description', field('description'));
  setInput('#pe-sellpoints', field('official_sellpoints') || field('key_features'));
  setInput('#pe-warranty-period', field('warranty_period'));
  setInput('#pe-warranty-policy', field('warranty_policy'));
  setInput('#pe-packing-list', field('packing_list'));
  const packageWeight = field('package_weight_g') || productValue('weight_g');
  setInput('#pe-package-weight', packageWeight);
  const dims = p.dims || {};
  const length = dims.length_mm ?? dims.length;
  const width = dims.width_mm ?? dims.width;
  const height = dims.height_mm ?? dims.height;
  setInput('#pe-dim-length', length ? Math.round(Number(length) / 10) : '');
  setInput('#pe-dim-width', width ? Math.round(Number(width) / 10) : '');
  setInput('#pe-dim-height', height ? Math.round(Number(height) / 10) : '');
  setRadio('pe-chemical', field('contains_chemical'));
  setRadio('pe-carcinogen', field('contains_carcinogen'));
  setRadio('pe-battery', field('battery_type'));
  setRadio('pe-dangerous', field('dangerous_flag'));
  titleCount();
}

function variantRowHtml(variant) {
  return `<tr data-vid="${escapeHtml(String(variant?.id ?? `new-${newVariantSeq++}`))}">
    <td><input class="pe-input" data-vf="variant_name" value="${escapeHtml(variant?.variant_name || '')}" placeholder="如 Color: Red" /></td>
    <td><input class="pe-input" data-vf="merchant_sku" value="${escapeHtml(variant?.merchant_sku || '')}" placeholder="SKU" /></td>
    <td><input class="pe-input" data-vf="stock" type="number" min="0" step="1" value="${Number(variant?.stock || 0)}" /></td>
    <td><div class="pe-price-wrap"><span>¥</span><input class="pe-input" data-vf="price" value="${escapeHtml(variant?.price || '')}" placeholder="待补" /></div></td>
    <td><div class="pe-price-wrap"><span>¥</span><input class="pe-input" data-vf="promo_price" value="${escapeHtml(variant?.promo_price || '')}" placeholder="待补" /></div></td>
    <td><div class="pe-price-wrap"><span>¥</span><input class="pe-input" data-vf="list_price" value="" placeholder="待补" readonly /></div></td>
    <td><input class="pe-input" value="" placeholder="待补" readonly /></td>
  </tr>`;
}

function renderVariants() {
  const tbody = $('#pe-variant-table tbody');
  if (!tbody) return;
  const variants = current?.variants || [];
  tbody.innerHTML = variants.length
    ? variants.map(variantRowHtml).join('')
    : `<tr class="pe-variant-empty"><td colspan="7">还没有库存单位；可以新增一条规格。</td></tr>`;
  $('#pe-variant-hint').textContent = variants.length
    ? `${variants.length} 个规格 · 库存合计 ${variants.reduce((sum, item) => sum + Number(item.stock || 0), 0)} 件 · 价格未填时保留待补`
    : '没有规格；新增也不会伪造价格或库存。';
}

function addVariantRow() {
  const tbody = $('#pe-variant-table tbody');
  if (!tbody) return;
  const empty = tbody.querySelector('.pe-variant-empty');
  if (empty) empty.remove();
  tbody.insertAdjacentHTML('beforeend', variantRowHtml({}));
}

async function saveVariants() {
  const rows = $$('#pe-variant-table tbody tr[data-vid]');
  if (!rows.length) { toast('没有可保存的规格', 'warn'); return; }
  const button = $('#pe-save-variants');
  if (button) button.disabled = true;
  let saved = 0;
  let failed = 0;
  for (const row of rows) {
    const idText = row.dataset.vid || '';
    const payload = {
      product_id: productId,
      variant_name: row.querySelector('[data-vf="variant_name"]')?.value?.trim() || '',
      merchant_sku: row.querySelector('[data-vf="merchant_sku"]')?.value?.trim() || '',
      stock: row.querySelector('[data-vf="stock"]')?.value || '0',
      price: row.querySelector('[data-vf="price"]')?.value?.trim() || '',
      promo_price: row.querySelector('[data-vf="promo_price"]')?.value?.trim() || '',
      position: saved,
    };
    if (idText && !idText.startsWith('new-')) payload.id = Number(idText);
    try {
      await api('/api/v1/ops/variant_save', { method: 'POST', body: payload });
      saved += 1;
    } catch (err) {
      failed += 1;
      toast(`${err.message || '规格保存失败'}${err.hint ? `｜${err.hint}` : ''}`, 'bad');
    }
  }
  if (button) button.disabled = false;
  if (saved && !failed) {
    toast(`已保存 ${saved} 个本地规格；价格与库存只存在本工作台`, 'ok');
    await load();
  } else if (saved || failed) {
    toast(`保存完成：成功 ${saved} 个，失败 ${failed} 个`, failed ? 'bad' : 'warn');
    if (saved) await load();
  }
}

function setActiveTab(tab) {
  $$('#pe-tabs [data-tab]').forEach((button) => button.classList.toggle('on', button.dataset.tab === tab));
}

function goToPane(tab, shouldScroll = true) {
  const pane = document.querySelector(`.pe-pane[data-pane="${tab}"]`);
  setActiveTab(tab);
  if (shouldScroll && pane) {
    pane.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
}

function syncTabToScroll() {
  const panes = $$('.pe-pane');
  if (!panes.length) return;
  const threshold = 145;
  let currentTab = panes[0].dataset.pane;
  for (const pane of panes) {
    if (pane.getBoundingClientRect().top <= threshold) currentTab = pane.dataset.pane;
  }
  const nearBottom = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 4;
  if (nearBottom) currentTab = panes[panes.length - 1].dataset.pane;
  setActiveTab(currentTab);
}

function collectFields() {
  const fields = {};
  const entries = [
    ['category_path', $('#pe-category')?.value],
    ['brand', $('#pe-brand')?.value],
    ['model', $('#pe-model')?.value],
    ['search_terms', $('#pe-search-terms')?.value],
    ['material', $('#pe-material')?.value],
    ['color', $('#pe-color')?.value],
    ['style', $('#pe-style')?.value],
    ['title_en', $('#pe-title-en')?.value],
    ['description', $('#pe-description')?.value],
    ['official_sellpoints', $('#pe-sellpoints')?.value],
    ['warranty_period', $('#pe-warranty-period')?.value],
    ['warranty_policy', $('#pe-warranty-policy')?.value],
    ['packing_list', $('#pe-packing-list')?.value],
    ['package_weight_g', $('#pe-package-weight')?.value],
    ['contains_chemical', getRadio('pe-chemical')],
    ['contains_carcinogen', getRadio('pe-carcinogen')],
    ['battery_type', getRadio('pe-battery')],
    ['dangerous_flag', getRadio('pe-dangerous')],
  ];
  entries.forEach(([key, raw]) => {
    const value = String(raw ?? '').trim();
    if (value !== '') fields[key] = value;
  });
  return fields;
}

function collectDimsPatch() {
  const l = Number($('#pe-dim-length')?.value || 0);
  const w = Number($('#pe-dim-width')?.value || 0);
  const h = Number($('#pe-dim-height')?.value || 0);
  if (!l || !w || !h) return null;
  return { length: Math.round(l * 10), width: Math.round(w * 10), height: Math.round(h * 10), unit: 'mm' };
}

async function saveProduct() {
  if (!current) return;
  const title = $('#pe-title-input')?.value?.trim() || '';
  if (!title) { toast('商品名称不能为空', 'bad'); return; }
  const button = $('#pe-save');
  button.disabled = true;
  button.classList.add('is-saving');
  button.textContent = '保存中…';
  try {
    const patch = { title };
    const dims = collectDimsPatch();
    if (dims) patch.dims = dims;
    const body = {
      id: productId,
      patch,
      fields: collectFields(),
      note: current.is_test ? '商品编辑页保存（本地样板）' : '商品编辑页保存（本地档案）',
    };
    await api('/api/v1/m2/product_update', { method: 'POST', body });
    toast('已保存到本地商品档案；没有写入 TikTok 店铺', 'ok');
    await load();
  } catch (err) {
    toast(`${err.message || '保存失败'}${err.hint ? `｜${err.hint}` : ''}`, 'bad');
  } finally {
    button.disabled = false;
    button.classList.remove('is-saving');
    button.textContent = '保存本地修改';
  }
}

function showModal(title, bodyHtml, actionsHtml = '') {
  const root = $('#pe-modal-root');
  root.innerHTML = `<div class="pe-modal-mask" data-modal-close></div><div class="pe-modal" role="dialog" aria-modal="true" aria-labelledby="pe-modal-title">
    <div class="pe-modal-head"><h3 id="pe-modal-title">${escapeHtml(title)}</h3><button class="pe-modal-close" type="button" data-modal-close aria-label="关闭">×</button></div>
    <div class="pe-modal-body">${bodyHtml}</div>
    ${actionsHtml ? `<div class="pe-modal-actions">${actionsHtml}</div>` : ''}
  </div>`;
  root.classList.add('is-open');
  root.querySelectorAll('[data-modal-close]').forEach((node) => node.addEventListener('click', () => {
    root.classList.remove('is-open');
    root.innerHTML = '';
  }));
  root.querySelector('.pe-modal-mask')?.addEventListener('click', () => {
    root.classList.remove('is-open');
    root.innerHTML = '';
  });
}

function helpModal() {
  showModal('这一页能做什么', `
    <p>这是本地商品编辑页，版式参考了电商后台的“左预览 / 右分区表单 / 底部操作”结构。</p>
    <ul>
      <li>商品名称、图片和 SKU 来自本地档案或公开商品页，不冒充平台授权数据。</li>
      <li>页面只读写本地商品档案；未连接 TikTok 店铺，所以没有线上同步、上传、销量或平台审核状态。</li>
      <li>空字段显示「待补」，不用 0、行业均值或参考商品信息替代。</li>
    </ul>
    <p class="muted">底部被禁用的「恢复 TikTok 原样」「上传到 TikTok」要等真实店铺 API 接入后才可用。</p>
  `);
}

function precheckModal() {
  const missing = current?.completeness?.missing_labels || [];
  const readiness = current?.readiness || {};
  const issues = readiness.issues || [];
  const missingHtml = missing.length
    ? missing.map((label) => `<span class="pe-check-pill">${escapeHtml(label)}</span>`).join('')
    : '<span class="pe-check-pill ok">必填项已齐</span>';
  const issueHtml = issues.length
    ? `<ul>${issues.map((item) => `<li>${escapeHtml(item.label || item.code)}${item.fields?.length ? `：${item.fields.map((x) => escapeHtml(x)).join('、')}` : ''}</li>`).join('')}</ul>`
    : '<p>本地档案没有阻塞项。</p>';
  showModal('提交前校验', `
    <p><strong>这是本地校验，不是 TikTok 审核。</strong></p>
    <p>必填项缺口：</p>
    <div>${missingHtml}</div>
    <p style="margin-top:14px">本地就绪度：${escapeHtml(readiness.label || '待检查')}（完整度 ${Number(current?.completeness?.score || 0)}%）</p>
    ${issueHtml}
    <p class="muted">校验不会自动补字段；缺失项保持待补。</p>
  `);
}

function evidenceModal() {
  const fields = current?.fields || {};
  const rows = Object.entries(fields).map(([key, item]) => `<tr>
    <td style="padding:7px 6px;border-bottom:1px solid #edf0f2"><code>${escapeHtml(key)}</code></td>
    <td style="padding:7px 6px;border-bottom:1px solid #edf0f2">${escapeHtml(short(item.value, 100))}</td>
    <td style="padding:7px 6px;border-bottom:1px solid #edf0f2">${escapeHtml(SOURCE_LABEL[item.source] || item.source || '—')}</td>
  </tr>`).join('');
  showModal('字段来源', `
    <p>下面是本地商品档案当前的字段来源；没有来源的字段保持待补。</p>
    <div style="overflow:auto;border:1px solid #e9edf0;border-radius:8px">
      <table style="width:100%;border-collapse:collapse;font-size:12px">
        <thead><tr style="background:#f8f9fa"><th style="padding:8px 6px;text-align:left">字段</th><th style="padding:8px 6px;text-align:left">值</th><th style="padding:8px 6px;text-align:left">来源</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="3" style="padding:12px;color:#8a9098">还没有字段</td></tr>'}</tbody>
      </table>
    </div>
    <p class="muted">字段来源按实际写入标记；手填、导入或页面读取，不冒充平台数据。</p>
  `);
}

async function load() {
  if (!Number.isFinite(productId) || productId <= 0) {
    toast('地址里缺商品 id；请从商品档案点商品名称进入', 'bad');
    $('#pe-head-title').textContent = '打不开商品';
    return;
  }
  try {
    const { data } = await api(`/api/v1/m2/product?id=${productId}`);
    current = data;
    activeImage = 0;
    updateChrome();
    populateFields();
    renderPreview();
    renderThumbs();
    renderVariants();
    const initialTab = params.get('tab') || 'basic';
    goToPane(initialTab, Boolean(params.get('tab')));
    syncTabToScroll();
  } catch (err) {
    toast(`${err.message || '商品读取失败'}${err.hint ? `｜${err.hint}` : ''}`, 'bad');
    $('#pe-head-title').textContent = '商品读取失败';
    $('#pe-preview-title').textContent = '商品读取失败';
  }
}

/* ------------------------------------------------------------ 交互 */
$('#pe-title-input')?.addEventListener('input', titleCount);
$('#pe-tabs')?.addEventListener('click', (event) => {
  const button = event.target.closest('[data-tab]');
  if (!button) return;
  goToPane(button.dataset.tab, true);
});
$('#pe-save')?.addEventListener('click', saveProduct);
$('#pe-precheck')?.addEventListener('click', precheckModal);
$('#pe-help')?.addEventListener('click', helpModal);
$('#pe-preview-help')?.addEventListener('click', helpModal);
$('#pe-evidence-link')?.addEventListener('click', evidenceModal);
$('#pe-add-variant')?.addEventListener('click', addVariantRow);
$('#pe-save-variants')?.addEventListener('click', saveVariants);
$('#pe-upload-box')?.addEventListener('click', () => {
  toast('待接入：浏览器上传通道还没开；图片由本地资料包或公开商品页写入。导入图片保留原始来源。', 'warn');
});

let scrollRaf = false;
window.addEventListener('scroll', () => {
  if (scrollRaf) return;
  scrollRaf = true;
  requestAnimationFrame(() => {
    scrollRaf = false;
    syncTabToScroll();
  });
}, { passive: true });

load();
