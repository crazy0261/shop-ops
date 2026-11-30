import { api, fmtTime, pill, showError, toast, escapeHtml, shortJson } from '/app.js';

const $ = (sel) => document.querySelector(sel);
const params = new URLSearchParams(location.search);
const productId = Number(params.get('id'));
const initialEvidence = params.get('evidence');
let current = null;

const SOURCE_LABEL = { '1688': '1688', own: '自有', erp: 'ERP', manual: '手填', pod: 'POD', tiktok_shop: 'TikTok商城' };
const sourceLabel = (value) => SOURCE_LABEL[value] || value || '—';

const BASE_KEYS = ['title', 'title_en', 'category_id', 'category_path', 'cost_cny', 'weight_g', 'dims', 'price_ladder', 'moq', 'stock'];
const DIMS_KEYS = ['length_mm', 'width_mm', 'height_mm'];

function dimsText(dims) {
  if (!dims || !dims.length_mm) return 'missing';
  return `${dims.length_mm}×${dims.width_mm}×${dims.height_mm} mm`;
}

function sourceBadge(source) {
  if (!source) return '<span class="g1-src">—</span>';
  const cls = ['import', 'manual', 'ai', 'missing'].includes(source) ? source : '';
  return `<span class="g1-src ${cls}">${escapeHtml(source)}</span>`;
}

function confidenceText(value) {
  if (value === null || value === undefined) return '—';
  return Number(value).toFixed(2);
}

function displayValue(key, product) {
  const field = (product.fields || {})[key];
  if (key === 'dims') return dimsText(product.dims);
  if (['title', 'category_id', 'category_path', 'cost_cny', 'weight_g'].includes(key)) {
    const fromColumn = {
      title: product.title,
      title_en: product.title_en,
      category_id: product.category_id,
      category_path: product.category_path,
      cost_cny: product.cost_cny,
      weight_g: product.weight_g,
    }[key];
    return fromColumn ?? field?.value ?? 'missing';
  }
  return field?.value ?? 'missing';
}

function fieldRows(product) {
  const rows = [];
  const fields = product.fields || {};
  for (const key of BASE_KEYS) {
    rows.push({
      key,
      label: {
        title: '标题', title_en: '英文标题', category_id: '类目 ID', category_path: '类目路径',
        cost_cny: '成本 CNY', weight_g: '重量 g', dims: '尺寸 mm',
        price_ladder: '阶梯价', moq: '起批量', stock: '库存',
      }[key],
      value: displayValue(key, product),
      source: fields[key]?.source,
      confidence: fields[key]?.confidence,
      evidence: Boolean(fields[key]),
      editable: true,
    });
  }
  for (const [key, field] of Object.entries(fields)) {
    if (BASE_KEYS.includes(key)) continue;
    rows.push({
      key, label: key, value: field.value, source: field.source, confidence: field.confidence, evidence: true, editable: true,
    });
  }
  rows.push({ key: 'status', label: '状态', value: product.status, source: '—', confidence: null, evidence: false, editable: false });
  return rows;
}

function renderKv(product) {
  const cells = [
    ['来源', sourceLabel(product.source_type), `${product.source_ref || '无来源编号'} · 测试=${product.is_test}`],
    ['状态', product.status, `建档 ${fmtTime(product.created_at)}`],
    ['完整度', `${product.completeness.score}%`, `${product.completeness.template_label} · ${product.completeness.covered}/${product.completeness.required_total}`],
    ['素材', `${product.assets.length} 张`, `${product.field_count} 个字段 · 更新 ${fmtTime(product.updated_at)}`],
  ];
  $('#kv').innerHTML = cells.map(([k, v, n]) => `
    <div class="cell"><div class="k">${escapeHtml(k)}</div><div class="v">${escapeHtml(v)}</div><div class="n">${escapeHtml(n)}</div></div>
  `).join('');
}

function renderMissing(product) {
  const missing = product.completeness?.missing_labels || [];
  if (missing.length === 0) {
    $('#missing-alert').innerHTML = '<div class="alert ok"><span class="ttl">必填字段齐全</span>可以进入 Listing 前置检查（下游工作包）。</div>';
    return;
  }
  $('#missing-alert').innerHTML = `<div class="alert warn"><span class="ttl">还缺 ${missing.length} 个必填字段</span>${escapeHtml(missing.join('、'))}。缺就留空，不要用 0 或行业均值补。</div>`;
}

function renderGuard(guardResult) {
  const box = $('#guard-body');
  if (guardResult.pass) {
    box.innerHTML = '<div class="g1-guard-pass">通过：每个属性都能在 product_fields 找到来源，没有 AI 补参数。</div>';
    return;
  }
  const items = (guardResult.violations || []).map((item) => `
    <li><span class="mono">${escapeHtml(item.code)}</span> ${escapeHtml(item.message)}
      <div class="fix">怎么改：${escapeHtml(item.fix)}</div>
    </li>`).join('');
  box.innerHTML = `<div class="g1-guard-fail"><b>被闸门拦住（必须先修完再往下一环节）</b><ul>${items}</ul></div>`;
}

function renderFields(product) {
  const rows = fieldRows(product);
  const html = rows.map((row) => `
    <tr>
      <td><span class="mono">${escapeHtml(row.key)}</span><div class="note">${escapeHtml(row.label)}</div></td>
      <td>${escapeHtml(String(row.value ?? 'missing')).slice(0, 500)}</td>
      <td>${sourceBadge(row.source)}</td>
      <td><span class="mono">${confidenceText(row.confidence)}</span></td>
      <td>${row.evidence ? `<button class="btn ghost small evidence-field" data-key="${escapeHtml(row.key)}" type="button">证据</button>` : '<span class="n">无</span>'}</td>
      <td>${row.editable ? `<button class="btn ghost small edit-field" data-key="${escapeHtml(row.key)}" type="button">改</button>` : '—'}</td>
    </tr>`).join('');
  $('#fields-table').innerHTML = `<table class="grid">
    <thead><tr><th>字段</th><th>值</th><th>来源</th><th>置信度</th><th>证据</th><th>改字段</th></tr></thead>
    <tbody>${html}</tbody>
  </table>`;

  document.querySelectorAll('.evidence-field').forEach((button) => {
    button.addEventListener('click', () => openEvidence(button.dataset.key));
  });

  document.querySelectorAll('.edit-field').forEach((button) => {
    button.addEventListener('click', () => {
      const key = button.dataset.key;
      $('#edit-key').value = key;
      const value = key === 'dims'
        ? (product.dims?.length_mm ? `${product.dims.length_mm}×${product.dims.width_mm}×${product.dims.height_mm}` : '')
        : (product.fields?.[key]?.value ?? '');
      $('#edit-value').value = value || '';
      $('#edit-value').focus();
    });
  });
}

function renderImagesVariants(product) {
  const images = product.images || [];
  const variants = product.variants || [];
  const imageRows = images.map((image) => `
    <tr><td class="mono">#${image.id}</td><td>${escapeHtml(image.role || '—')}</td>
    <td class="mono">${escapeHtml(image.local_path || '—')}</td>
    <td class="mono">${image.width || '?'}×${image.height || '?'}</td>
    <td class="mono">${escapeHtml((image.sha256 || '—').slice(0, 16))}</td>
    <td class="mono">${escapeHtml(image.phash || '—')}</td></tr>`).join('');
  const variantRows = variants.map((variant) => `
    <tr><td class="mono">#${variant.id}</td><td>${escapeHtml(variant.variant_name || '—')}</td>
    <td class="mono">${escapeHtml(variant.merchant_sku || '—')}</td><td class="mono">${variant.stock ?? 'missing'}</td>
    <td class="mono">${variant.price ?? 'missing'}</td><td class="mono">${variant.promo_price ?? 'missing'}</td></tr>`).join('');
  $('#images-variants-hint').textContent = `${images.length} 张记录 · ${variants.length} 个 SKU`;
  $('#images-variants').innerHTML = `
    <div class="g1-detail-section"><label>product_images</label>
      ${images.length ? `<table class="grid"><thead><tr><th>id</th><th>role</th><th>local_path</th><th>尺寸</th><th>sha256</th><th>phash</th></tr></thead><tbody>${imageRows}</tbody></table>` : '<div class="g1-empty">没有 product_images 记录。</div>'}
    </div>
    <div class="g1-detail-section"><label>product_variants</label>
      ${variants.length ? `<table class="grid"><thead><tr><th>id</th><th>变体</th><th>SKU</th><th>库存</th><th>价格</th><th>活动价</th></tr></thead><tbody>${variantRows}</tbody></table>` : '<div class="g1-empty">没有 SKU 变体；货源文件未带 variants 时保持空，不编造。</div>'}
    </div>`;
}

async function openEvidence(key) {
  try {
    const { data } = await api(`/api/v1/m2/field_evidence?id=${productId}&key=${encodeURIComponent(key)}`);
    $('#evidence-title').textContent = `${key} · 单字段证据`;
    const evidence = data.evidence || {};
    const offer = data.offer || null;
    $('#evidence-body').innerHTML = `
      <div class="g1-detail-grid">
        <div><label>字段值</label><div class="mono">${escapeHtml(String(data.display_value ?? 'missing'))}</div></div>
        <div><label>来源 / 置信度</label><div>${sourceBadge(data.source)} · <span class="mono">${confidenceText(data.confidence)}</span></div></div>
        <div><label>单位</label><div>${escapeHtml(data.unit || '—')}</div></div>
        <div><label>最后写入</label><div>${escapeHtml(data.updated_by || '—')} · ${escapeHtml(fmtTime(data.updated_at))}</div></div>
      </div>
      <div class="g1-detail-section"><label>evidence JSON</label>
        <pre class="g1-json">${escapeHtml(JSON.stringify(evidence, null, 2))}</pre>
      </div>
      <div class="g1-detail-section"><label>可回查货源 offer</label>
        ${offer ? `<div class="g1-detail-grid">
          <div><label>offer_id</label><div class="mono">${escapeHtml(offer.offer_id)}</div></div>
          <div><label>标题</label><div>${escapeHtml(offer.title || '—')}</div></div>
          <div><label>适配器 / 模式</label><div>${escapeHtml(offer.adapter || '—')} / ${escapeHtml(offer.source_mode || '—')}</div></div>
          <div><label>采集时间</label><div>${escapeHtml(fmtTime(offer.collected_at))}</div></div>
          <div><label>阶梯价</label><div class="g1-ladder">${(offer.price_ladder || []).map((tier) => `${tier.min_qty}-${tier.max_qty ?? '+'} : ¥${tier.price}`).join('<br>') || 'missing'}</div></div>
          <div><label>MOQ / 库存</label><div>${offer.moq ?? 'missing'} / ${offer.stock ?? 'missing'}</div></div>
          <div><label>供应商</label><div>${escapeHtml(offer.supplier_name || '—')} · <span class="mono">${escapeHtml(offer.supplier_id || '')}</span></div></div>
          <div><label>详情链接</label><div>${offer.detail_url ? `<a href="${escapeHtml(offer.detail_url)}" target="_blank" rel="noopener">打开</a>` : 'missing'}</div></div>
        </div>` : '<div class="g1-empty">这条字段没有 offer_id 证据（可能来自旧数据或人工改）。</div>'}
      </div>`;
    $('#evidence-dialog').classList.add('open');
    $('#evidence-dialog').setAttribute('aria-hidden', 'false');
  } catch (err) {
    showError($('#detail-error'), err, '字段证据读取失败');
  }
}

function closeEvidence() {
  $('#evidence-dialog').classList.remove('open');
  $('#evidence-dialog').setAttribute('aria-hidden', 'true');
}

function renderAssets(product) {
  $('#asset-hint').textContent = `${product.assets.length} 张 · 同商品 pHash 判重`;
  if (!product.assets.length) {
    $('#asset-wall').innerHTML = '<div class="g1-empty">还没有素材。导入货源时会自动落图；也可以从下方挂接本地图片。</div>';
    return;
  }
  $('#asset-wall').innerHTML = `<div class="g1-asset-grid">${product.assets.map((asset) => `
    <div class="g1-asset">
      <img class="thumb" src="/api/v1/m2/asset?id=${asset.id}" alt="${escapeHtml(product.title)} 素材 ${asset.id}" loading="lazy">
      <div class="meta">#${asset.id} · <b>${escapeHtml(asset.origin)}</b><br>${escapeHtml(asset.kind)} · ${escapeHtml(asset.phash || '无指纹')}<br>${escapeHtml(asset.license_note || '')}</div>
      <ul class="lineage">${(asset.lineage || []).map((line) => `
        <li>${escapeHtml(line.op)}${line.model ? ' · ' + escapeHtml(line.model) : ''} · ${escapeHtml(fmtTime(line.created_at))}<br>${escapeHtml(shortJson(line.prompt || '', 90))}</li>`).join('')}
      </ul>
    </div>`).join('')}</div>`;
}

function renderTimeline(product) {
  $('#timeline-hint').textContent = `${product.events.length} 条（最新在前）`;
  if (!product.events.length) {
    $('#timeline').innerHTML = '<div class="g1-empty">还没有事件。</div>';
    return;
  }
  $('#timeline').innerHTML = `<div class="g1-timeline">${product.events.map((event) => `
    <div class="row">
      <div class="t">${escapeHtml(fmtTime(event.created_at))}</div>
      <div class="type">${escapeHtml(event.type)}</div>
      <div class="body"><span class="mono">${escapeHtml(event.actor)}</span> · ${escapeHtml(shortJson(event.payload, 260))}</div>
    </div>`).join('')}</div>`;
}

async function load() {
  if (!Number.isFinite(productId) || productId <= 0) {
    showError($('#detail-error'), { code: 'E_PARAM', message: '地址里缺商品 id', hint: '从商品档案列表点标题进入' }, '打不开商品');
    return;
  }
  try {
    const { data } = await api(`/api/v1/m2/product?id=${productId}`);
    current = data;
    $('#product-title').textContent = data.title;
    $('#product-sub').textContent = `${sourceLabel(data.source_type)} · ${data.source_ref || '无来源编号'} · 更新 ${fmtTime(data.updated_at)}`;
    $('#status-select').value = data.status;
    renderKv(data);
    renderMissing(data);
    renderGuard(data.guard || { pass: false, violations: [] });
    renderFields(data);
    renderImagesVariants(data);
    renderAssets(data);
    renderTimeline(data);
    if (initialEvidence) openEvidence(initialEvidence);
  } catch (err) {
    showError($('#detail-error'), err, '商品详情读取失败');
  }
}

async function saveField() {
  const key = $('#edit-key').value.trim();
  const value = $('#edit-value').value;
  const note = $('#edit-note').value.trim();
  if (!key) { toast('先填字段名', 'bad'); return; }
  const baseColumns = ['title', 'category_id', 'cost_cny', 'weight_g', 'dims'];
  const body = { id: productId, note, patch: {}, fields: {} };
  if (baseColumns.includes(key)) body.patch[key] = value;
  else body.fields[key] = value;
  try {
    await api('/api/v1/m2/product_update', { method: 'POST', body });
    toast(`已改 ${key}；来源标 manual，事件已写`, 'ok');
    $('#edit-key').value = '';
    $('#edit-value').value = '';
    $('#edit-note').value = '';
    await load();
  } catch (err) {
    toast(`${err.code} ${err.message}｜${err.hint}`, 'bad');
  }
}

async function applyStatus() {
  const status = $('#status-select').value;
  try {
    const { data } = await api('/api/v1/m2/product_status', { method: 'POST', body: { ids: [productId], status } });
    toast(data.updated ? `状态改为 ${status}` : `已经是 ${status}`, 'ok');
    await load();
  } catch (err) {
    toast(`${err.code} ${err.message}｜${err.hint}`, 'bad');
  }
}

async function attachMedia() {
  const path = $('#attach-path').value.trim();
  const origin = $('#attach-origin').value;
  const license = $('#attach-license').value.trim();
  if (!path) { toast('填本地图片路径', 'bad'); return; }
  if (!license) { toast('license_note 必填：写清来源与授权状态', 'bad'); return; }
  try {
    const { data } = await api('/api/v1/m2/media_attach', {
      method: 'POST',
      body: { product_id: productId, path, origin, license_note: license },
    });
    toast(data.deduped ? '这张图已存在（pHash 判重），没有重复落盘' : `已落盘：${data.phash}`, data.deduped ? 'warn' : 'ok');
    $('#attach-path').value = '';
    await load();
  } catch (err) {
    toast(`${err.code} ${err.message}｜${err.hint}`, 'bad');
  }
}

$('#save-field').addEventListener('click', saveField);
$('#apply-status').addEventListener('click', applyStatus);
$('#attach-media').addEventListener('click', attachMedia);
$('#close-evidence').addEventListener('click', closeEvidence);
$('#evidence-dialog').addEventListener('click', (event) => {
  if (event.target.id === 'evidence-dialog') closeEvidence();
});

load();
