import { api, fmtTime, toast, showError, escapeHtml } from '/app.js';

const $ = (sel) => document.querySelector(sel);
const params = new URLSearchParams(location.search);
const state = {
  ws: params.get('ws') || 'demo',
  from: params.get('from') || 'desk',
  id: params.get('id') || null,
  productId: params.get('product_id') || null,
  listing: null,
  categories: [],
  selectedAssets: new Set(),
};

const LOCKED = new Set(['ready', 'submitted', 'live']);
const STATUS = {
  draft: { label: '草稿', cls: '' },
  precheck: { label: '已预检', cls: 'warn' },
  ready: { label: '可提交', cls: 'ok' },
  submitted: { label: '已提交', cls: 'ink' },
  live: { label: '在线', cls: 'ok' },
  rejected: { label: '被拒', cls: 'bad' },
  paused: { label: '暂停', cls: 'warn' },
};
const wq = () => `workspace_id=${encodeURIComponent(state.ws)}`;

function statusBadge(status) {
  const item = STATUS[status] || { label: status, cls: '' };
  return `<span class="pill ${item.cls}">${escapeHtml(item.label)}</span>`;
}

function field(label, name, value, opts = {}) {
  const required = opts.required ? ' <span class="required">*</span>' : '';
  const attrs = `id="${name}" ${opts.full ? 'class="full"' : ''} ${opts.readonly ? 'readonly' : ''} ${opts.disabled ? 'disabled' : ''}`;
  const hint = opts.hint ? `<span class="hint">${escapeHtml(opts.hint)}</span>` : '';
  const input = opts.textarea
    ? `<textarea id="${name}" ${opts.disabled ? 'disabled' : ''}>${escapeHtml(value == null ? '' : String(value))}</textarea>`
    : `<input id="${name}" type="${opts.type || 'text'}" value="${escapeHtml(value == null ? '' : String(value))}" ${opts.readonly ? 'readonly' : ''} ${opts.disabled ? 'disabled' : ''} />`;
  return `<div class="g2-field ${opts.full ? 'full' : ''}"><label for="${name}">${escapeHtml(label)}${required}</label>${input}${hint}</div>`;
}

function categorySelect(current, disabled) {
  const groups = {};
  for (const leaf of state.categories) {
    const root = leaf.path.split(' > ')[0] || '其他';
    (groups[root] = groups[root] || []).push(leaf);
  }
  const options = Object.entries(groups).map(([root, leaves]) => `<optgroup label="${escapeHtml(root)}">${leaves.map((leaf) =>
    `<option value="${escapeHtml(leaf.category_key)}" ${leaf.category_key === current ? 'selected' : ''}>${escapeHtml(leaf.path)}</option>`).join('')}</optgroup>`).join('');
  return `<select id="category-key" ${disabled ? 'disabled' : ''}><option value="">选择 tiktok_categories 叶子</option>${options}</select>`;
}

function categoryInfo(key) {
  const leaf = state.categories.find((x) => x.category_key === key) || state.listing?.category_node;
  if (!leaf) return { id: '未选择', verified: false, path: '未选择' };
  return {
    id: leaf.tiktok_category_id || '未核对（沙箱）',
    verified: !!leaf.is_verified,
    path: leaf.path || '',
  };
}

function imageGrid(assets, disabled) {
  if (!assets || !assets.length) return '<p class="g2-empty">商品档案还没有图片素材；先在商品图片工作台上传主图。</p>';
  return `<div class="g2-image-grid">${assets.map((asset) => {
    const on = state.selectedAssets.has(asset.id);
    return `<div class="g2-image-card ${on ? 'on' : ''}" data-asset="${asset.id}" role="button" tabindex="0">
      <img src="/api/v1/m3/asset_preview?${wq()}&id=${asset.id}" alt="素材 ${asset.id}" loading="lazy" />
      <span class="mark">${on ? '已选' : '选图'}</span>
      <div class="cap">#${asset.id} ${escapeHtml((asset.path || '').split('/').pop() || '')}</div>
    </div>`;
  }).join('')}</div>`;
}

function attributeRows(attrs) {
  const entries = Object.entries(attrs || {});
  const rows = entries.length ? entries : [['', '']];
  return rows.map(([key, value]) => `<tr>
    <td><input class="attr-key" value="${escapeHtml(String(key))}" placeholder="material / dimensions" /></td>
    <td><input class="attr-value" value="${escapeHtml(String(value))}" placeholder="值" /></td>
    <td><button class="row-del" type="button" data-del-attr>删除</button></td>
  </tr>`).join('');
}

function renderEditor() {
  const listing = state.listing;
  const main = $('#editor-main');
  if (!listing) {
    main.innerHTML = `<div class="g2-empty">没有可编辑的 Listing。回 <a href="${backHref()}">${state.from === 'queue' ? '产品发布队列' : '上架台'}</a> 生成草稿。</div>`;
    return;
  }
  const payload = listing.payload || {};
  const locked = LOCKED.has(listing.status);
  const assets = listing.product_assets || [];
  const currentCategory = payload.category?.key || listing.category_key || '';
  const info = categoryInfo(currentCategory);
  const compliance = payload.compliance || {};
  const logistics = payload.logistics || {};
  const dims = logistics.package_dims_cm || {};
  main.innerHTML = `
    <div class="g2-editor-section">
      <div class="g2-section-head"><h3>图片 <span class="required">*</span></h3><span id="asset-count">已选 ${state.selectedAssets.size} 张 · 主图第一张</span></div>
      ${imageGrid(assets, locked)}
      <p class="note">点击图片切换是否随 Listing 提交；上传平台图片在 ready 后执行。至少 1 张，建议 3–9 张、600×600 以上。</p>
    </div>
    <div class="g2-editor-section">
      <div class="g2-section-head"><h3>基本信息</h3><span>${locked ? 'READY / LIVE 已锁定' : '保存只写本地草稿'}</span></div>
      <div class="g2-form-grid">
        ${field('商品标题', 'title', payload.title || listing.title || '', { full: true, required: true, disabled: locked, hint: '英文 25–255 字符；中文会被闸门拦住' })}
        ${field('品牌', 'brand', payload.brand || 'No Brand', { disabled: locked, hint: '无品牌填 No Brand' })}
        ${field('关键词', 'keywords', (payload.keywords || []).join(', '), { disabled: locked, hint: '逗号分隔，≤250 字符' })}
        <div class="g2-field full">
          <label for="category-key">类目 <span class="required">*</span></label>
          <div class="g2-cat-row">
            ${categorySelect(currentCategory, locked)}
            <input id="category-id" type="text" readonly value="${escapeHtml(info.id)}" />
          </div>
          <span class="hint" id="cat-note">${escapeHtml(info.path)} · ${info.verified ? 'ID 已核对' : '未核对，只能走沙箱；不许手填自由文本'}</span>
        </div>
        ${field('商家 SKU', 'sku', payload.sku || listing.sku || '', { required: true, disabled: locked, hint: '店铺内唯一' })}
        ${field('价格 USD', 'price', payload.price?.amount || '', { required: true, disabled: locked, hint: '>0，USD' })}
        ${field('库存', 'stock', listing.stock ?? payload.stock ?? 0, { required: true, disabled: locked, hint: '>0；0 不许提交' })}
        ${field('货币', 'currency', payload.price?.currency || 'USD', { readonly: true, disabled: true })}
      </div>
    </div>
    <div class="g2-editor-section">
      <div class="g2-section-head"><h3>五点与描述</h3><span>英文；文案 guard 再检查</span></div>
      <div class="g2-form-grid">
        ${field('五点卖点（每行一条）', 'bullets', (payload.bullets || []).join('\n'), { full: true, textarea: true, disabled: locked, hint: '3–5 条，每条 ≤220 字符' })}
        ${field('商品描述', 'description', payload.description || '', { full: true, textarea: true, disabled: locked, hint: '200–4000 字符；说明规格/场景/包装' })}
      </div>
    </div>
    <div class="g2-editor-section">
      <div class="g2-section-head"><h3>属性 <span class="required">*</span></h3><span>来源=manual，预检校验必填与来源</span></div>
      <table class="g2-attr-table"><thead><tr><th style="width:32%">属性键</th><th>值</th><th style="width:42px"></th></tr></thead><tbody id="attr-body">${attributeRows(payload.attributes)}</tbody></table>
      <button class="btn ghost small g2-attr-add" id="add-attr" type="button" ${locked ? 'disabled' : ''}>+ 增加属性</button>
      <p class="note">演示夹具必填 material / dimensions；没有依据的属性和值不许编。</p>
    </div>
    <div class="g2-editor-section">
      <div class="g2-section-head"><h3>合规与物流</h3><span>四项合规 + 包装重量/三边</span></div>
      <div class="g2-inline-checks">
        <label><input type="checkbox" id="c-chemical" ${compliance.chemical_free ? 'checked' : ''} ${locked ? 'disabled' : ''} /> 不含化学危险</label>
        <label><input type="checkbox" id="c-battery" ${compliance.no_battery ? 'checked' : ''} ${locked ? 'disabled' : ''} /> 不含电池</label>
        <label><input type="checkbox" id="c-carcino" ${compliance.no_carcinogen ? 'checked' : ''} ${locked ? 'disabled' : ''} /> 不含致癌物</label>
        <label><input type="checkbox" id="c-danger" ${compliance.not_dangerous ? 'checked' : ''} ${locked ? 'disabled' : ''} /> 非危险品</label>
        <label><input type="checkbox" id="free-shipping" ${logistics.free_shipping !== false ? 'checked' : ''} ${locked ? 'disabled' : ''} /> 认包邮</label>
      </div>
      <div class="g2-form-grid" style="margin-top:10px">
        ${field('包装重量 g', 'package-weight', logistics.package_weight_g || 0, { disabled: locked, hint: '不是单品裸重' })}
        ${field('包装长 cm', 'package-l', dims.length || '', { disabled: locked })}
        ${field('包装宽 cm', 'package-w', dims.width || '', { disabled: locked })}
        ${field('包装高 cm', 'package-h', dims.height || '', { disabled: locked })}
      </div>
    </div>
    <div class="g2-savebar">
      <button class="btn" id="btn-save-bottom" type="button" ${locked ? 'disabled' : ''}>保存草稿</button>
      <button class="btn ghost" id="btn-precheck-bottom" type="button" ${locked ? 'disabled' : ''}>保存并预检</button>
      <span class="note" id="save-state">${locked ? 'ready 后改动会被锁；先暂停 / 回草稿' : '保存会重置为 draft，并清空旧 readiness'}</span>
    </div>`;
  bindEditor();
  renderPreview();
  renderReadiness();
  renderSideActions();
  renderEvents();
}

function bindEditor() {
  document.querySelectorAll('[data-asset]').forEach((card) => {
    card.addEventListener('click', () => {
      if (LOCKED.has(state.listing.status)) return;
      const id = Number(card.dataset.asset);
      if (state.selectedAssets.has(id)) state.selectedAssets.delete(id);
      else state.selectedAssets.add(id);
      card.classList.toggle('on', state.selectedAssets.has(id));
      const mark = card.querySelector('.mark');
      if (mark) mark.textContent = state.selectedAssets.has(id) ? '已选' : '选图';
      $('#asset-count').textContent = `已选 ${state.selectedAssets.size} 张 · 主图第一张`;
      renderPreview();
    });
  });
  $('#add-attr')?.addEventListener('click', () => {
    const tr = document.createElement('tr');
    tr.innerHTML = '<td><input class="attr-key" placeholder="material / dimensions" /></td><td><input class="attr-value" placeholder="值" /></td><td><button class="row-del" type="button" data-del-attr>删除</button></td>';
    $('#attr-body').appendChild(tr);
    bindAttrDelete();
  });
  bindAttrDelete();
  $('#category-key')?.addEventListener('change', () => {
    const info = categoryInfo($('#category-key').value);
    $('#category-id').value = info.id;
    $('#cat-note').textContent = `${info.path} · ${info.verified ? 'ID 已核对' : '未核对，只能走沙箱；不许手填自由文本'}`;
  });
  ['#title', '#price', '#stock', '#sku', '#brand', '#keywords'].forEach((sel) => $(sel)?.addEventListener('input', renderPreview));
  $('#btn-save-bottom')?.addEventListener('click', () => save(false));
  $('#btn-precheck-bottom')?.addEventListener('click', () => save(true));
}

function bindAttrDelete() {
  document.querySelectorAll('[data-del-attr]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const tr = btn.closest('tr');
      if ($('#attr-body').children.length <= 1) {
        tr.querySelectorAll('input').forEach((input) => { input.value = ''; });
        return;
      }
      tr.remove();
    });
  });
}

function collect() {
  const bullets = ($('#bullets')?.value || '').split('\n').map((x) => x.trim()).filter(Boolean);
  const attributes = {};
  document.querySelectorAll('#attr-body tr').forEach((tr) => {
    const key = tr.querySelector('.attr-key')?.value.trim();
    const value = tr.querySelector('.attr-value')?.value.trim();
    if (key) attributes[key] = value || '';
  });
  return {
    title: $('#title').value.trim(),
    brand: $('#brand').value.trim(),
    keywords: ($('#keywords').value || '').split(',').map((x) => x.trim()).filter(Boolean),
    category_key: $('#category-key').value,
    sku: $('#sku').value.trim(),
    price: $('#price').value.trim(),
    stock: Number($('#stock').value),
    bullets,
    description: $('#description').value,
    attributes,
    asset_ids: [...state.selectedAssets],
    compliance: {
      chemical_free: $('#c-chemical').checked,
      no_battery: $('#c-battery').checked,
      no_carcinogen: $('#c-carcino').checked,
      not_dangerous: $('#c-danger').checked,
    },
    logistics: {
      package_weight_g: Number($('#package-weight').value || 0),
      package_dims_cm: {
        length: $('#package-l').value.trim(),
        width: $('#package-w').value.trim(),
        height: $('#package-h').value.trim(),
      },
      free_shipping: $('#free-shipping').checked,
    },
  };
}

async function save(andPrecheck) {
  if (!state.listing || LOCKED.has(state.listing.status)) {
    toast('当前状态不能编辑；先暂停或回草稿', 'bad');
    return;
  }
  const btn = andPrecheck ? $('#btn-precheck-bottom') : $('#btn-save-bottom');
  if (btn) btn.disabled = true;
  try {
    const body = collect();
    const res = await api(`/api/v1/m3/listing_update?${wq()}`, {
      method: 'POST', body: { listing_id: state.listing.id, ...body },
    });
    state.listing = res.data;
    state.selectedAssets = new Set((res.data.payload || {}).asset_ids || []);
    toast(andPrecheck ? '已保存，正在预检…' : '已保存为草稿', 'ok');
    if (andPrecheck) {
      const pre = await api(`/api/v1/m3/listing_precheck?${wq()}`, { method: 'POST', body: { listing_id: state.listing.id } });
      state.listing = pre.data;
      toast(pre.data.readiness?.ready ? '预检通过，可进 ready' : `预检拦住 ${pre.data.readiness?.missing?.length || 0} 项`, pre.data.readiness?.ready ? 'ok' : 'bad');
    }
    await refresh(false);
  } catch (err) {
    toast(`${err.code || ''} ${err.message || err}｜${err.hint || ''}`, 'bad');
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function refresh(render = true) {
  if (state.listing?.id) {
    const res = await api(`/api/v1/m3/listing_detail?${wq()}&id=${state.listing.id}`);
    state.listing = res.data;
    state.selectedAssets = new Set((res.data.payload || {}).asset_ids || []);
  }
  if (render) renderEditor();
}

function renderPreview() {
  const l = state.listing || {};
  const title = ($('#title')?.value || l.payload?.title || l.title || '未命名 Listing').trim();
  const price = ($('#price')?.value || l.payload?.price?.amount || '0.00').trim();
  const sku = ($('#sku')?.value || l.payload?.sku || '—').trim();
  const stock = ($('#stock')?.value || l.stock || 0);
  $('#pv-title').textContent = title;
  $('#pv-price').textContent = `$${price || '—'}`;
  $('#pv-meta').textContent = `${sku} · stock ${stock} · ${categoryInfo($('#category-key')?.value || l.category_key).path.split(' > ').pop() || '—'}`;
  const selected = [...state.selectedAssets];
  const assets = l.product_assets || [];
  const first = assets.find((x) => selected.includes(x.id)) || assets[0];
  $('#preview-img-wrap').innerHTML = first
    ? `<img class="g2-preview-img" src="/api/v1/m3/asset_preview?${wq()}&id=${first.id}" alt="主图预览" />`
    : '<div class="g2-preview-img"></div>';
  $('#pv-thumbs').innerHTML = assets.filter((x) => selected.includes(x.id)).slice(0, 4)
    .map((x) => `<img src="/api/v1/m3/asset_preview?${wq()}&id=${x.id}" alt="缩略图" />`).join('');
}

function readinessHtml(listing) {
  const readiness = listing.readiness || {};
  if (!Object.keys(readiness).length) return '<p class="g2-empty">保存并预检后，这里列出缺哪些必填项。</p>';
  const counts = readiness.counts || {};
  const missing = readiness.missing || [];
  const warnings = readiness.warnings || [];
  const checkRows = (readiness.checks || []).map((check) => {
    const ok = check.ok === true;
    const cls = ok ? 'pass' : (check.level === 'warn' ? 'warn' : 'fail');
    return `<div class="g2-check-row ${cls}"><span class="lv">${ok ? '通过' : (check.level === 'warn' ? '提醒' : '拦住')}</span><span class="msg"><b>${escapeHtml(check.code)}</b> ${escapeHtml(check.message || '')}</span><span class="fix">${escapeHtml(check.fix || '')}</span></div>`;
  }).join('');
  return `<div class="g2-readiness">
    <div class="g2-readiness-head"><b>${readiness.ready ? 'READY' : 'BLOCKED'}</b><span>${counts.passed ?? 0}/${counts.total ?? 0} · 缺 ${missing.length} · 提醒 ${warnings.length}</span></div>
    ${missing.length ? `<div class="g2-missing">${missing.map((m) => `<span class="m">【${escapeHtml(m.code)}】${escapeHtml(m.label || '')} — ${escapeHtml(m.fix || '')}</span>`).join('')}</div>` : ''}
    <div class="g2-check-list">${checkRows || '<div class="g2-empty">没有检查项</div>'}</div>
  </div>`;
}

function renderReadiness() {
  const listing = state.listing || {};
  const readiness = listing.readiness || {};
  $('#readiness-hint').textContent = Object.keys(readiness).length ? (readiness.ready ? '通过' : '被拦住') : '未跑';
  $('#readiness-body').innerHTML = readinessHtml(listing);
}

function renderSideActions() {
  const l = state.listing;
  if (!l) return;
  const readiness = l.readiness || {};
  const out = [];
  const editable = !LOCKED.has(l.status);
  if (editable) {
    out.push(['save', '保存草稿']);
    out.push(['precheck', '保存并预检']);
  }
  if (l.status === 'precheck' && readiness.ready) out.push(['ready', '标记 ready']);
  if (l.status === 'ready') out.push(['upload', '上传平台图片'], ['submit', '提交到沙箱'], ['pause', '暂停']);
  if (l.status === 'submitted') out.push(['sync', '同步沙箱状态']);
  if (l.status === 'live') out.push(['pause', '暂停']);
  if (l.status === 'paused') out.push(['reactivate', '回到 ready'], ['draft', '回草稿']);
  if (l.status === 'rejected') out.push(['draft', '回草稿重编']);
  out.push(['listing', state.from === 'queue' ? '返回产品发布队列' : '返回上架台']);
  $('#side-actions').innerHTML = out.map(([act, label]) =>
    `<button class="btn ${act === 'submit' ? '' : 'ghost'} small" data-action="${act}" type="button">${escapeHtml(label)}</button>`).join('');
  document.querySelectorAll('#side-actions [data-action]').forEach((btn) => {
    btn.addEventListener('click', () => sideAct(btn.dataset.action));
  });
}

async function sideAct(action) {
  if (action === 'save') { save(false); return; }
  if (action === 'precheck') { save(true); return; }
  if (action === 'listing') {
    location.href = backHref();
    return;
  }
  const map = {
    ready: ['/api/v1/m3/listing_ready', { listing_id: state.listing.id }],
    upload: ['/api/v1/m3/listing_images_upload', { listing_id: state.listing.id }],
    submit: ['/api/v1/m3/listing_submit', { listing_id: state.listing.id }],
    sync: ['/api/v1/m3/listing_sync', { listing_id: state.listing.id }],
    pause: ['/api/v1/m3/listing_pause', { listing_id: state.listing.id }],
    reactivate: ['/api/v1/m3/listing_status', { listing_id: state.listing.id, target: 'ready' }],
    draft: ['/api/v1/m3/listing_status', { listing_id: state.listing.id, target: 'draft' }],
  };
  const [url, body] = map[action] || [];
  if (!url) return;
  try {
    await api(`${url}?${wq()}`, { method: 'POST', body });
    toast(`${action} 完成`, 'ok');
    await refresh();
  } catch (err) {
    toast(`${err.code || ''} ${err.message || err}｜${err.hint || ''}`, 'bad');
  }
}

function renderEvents() {
  const events = state.listing?.events || [];
  $('#event-hint').textContent = `${events.length} 条`;
  $('#events-body').innerHTML = events.length ? `<div class="g2-events">${events.map((e) => `<div class="g2-event">
    <span class="t">${fmtTime(e.created_at).slice(5, 16)}</span>
    <span class="n">${escapeHtml(e.event || '')}</span>
    <span class="note">${escapeHtml(JSON.stringify(e.detail || {}))}</span>
  </div>`).join('')}</div>` : '<p class="g2-empty">暂无事件</p>';
}

function backHref() {
  const ws = encodeURIComponent(state.ws);
  return state.from === 'queue'
    ? `/pages/产品发布队列.html?workspace_id=${ws}`
    : `/pages/上架台.html?ws=${ws}`;
}

function setHeader() {
  const l = state.listing;
  $('#back-link').href = backHref();
  $('#back-link').textContent = state.from === 'queue' ? '返回产品发布队列' : '返回上架台';
  $('#id-badge').textContent = l ? `LISTING #${l.id} · v${l.version || 1}` : '';
  $('#status-badge').innerHTML = l ? statusBadge(l.status) : '—';
  document.querySelectorAll('#statusline [data-step]').forEach((node) => {
    node.classList.toggle('on', l && node.dataset.step === l.status);
  });
  const locked = l && LOCKED.has(l.status);
  $('#btn-save').disabled = !l || locked;
  $('#btn-save-precheck').disabled = !l || locked;
  $('#editor-notice').innerHTML = l
    ? `<strong>${escapeHtml(l.title || '未命名')}</strong> · 商品 #${l.product_id} · 状态 ${statusBadge(l.status)} · readiness ${l.readiness?.ready ? '通过' : '未通过'} · 保存写本地 payload_json，提交只进沙箱。${locked ? ' <span class="g2-lock-inline">当前状态已锁定字段；先暂停或回草稿。</span>' : ''}`
    : '没有可编辑的 Listing。';
}

async function boot() {
  try {
    const cat = await api(`/api/v1/m3/listing_categories?${wq()}`);
    state.categories = cat.data.leaves || [];
    if (!state.id && state.productId) {
      const created = await api(`/api/v1/m3/listing_generate?${wq()}`, { method: 'POST', body: { product_id: Number(state.productId) } });
      state.id = created.data.id;
      history.replaceState(null, '', `?ws=${encodeURIComponent(state.ws)}&id=${state.id}`);
    }
    if (!state.id) {
      $('#editor-main').innerHTML = `<div class="g2-empty">缺少 Listing id。请从 <a href="${backHref()}">${state.from === 'queue' ? '产品发布队列' : '上架台'}</a> 打开。</div>`;
      setHeader();
      return;
    }
    const detail = await api(`/api/v1/m3/listing_detail?${wq()}&id=${state.id}`);
    state.listing = detail.data;
    state.selectedAssets = new Set((state.listing.payload || {}).asset_ids || []);
    setHeader();
    renderEditor();
    bindHeader();
    $('#editor-notice').addEventListener('click', () => {});
  } catch (err) {
    showError($('#editor-main'), err, '读取 Listing 失败');
    setHeader();
  }
}

function bindHeader() {
  $('#btn-save').onclick = () => save(false);
  $('#btn-save-precheck').onclick = () => save(true);
}

boot();
