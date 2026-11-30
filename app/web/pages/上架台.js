import { api, fmtTime, toast, showError, escapeHtml } from '/app.js';

const $ = (sel) => document.querySelector(sel);
const params = new URLSearchParams(location.search);
const state = {
  ws: params.get('ws') || 'g2demo',
  rows: [],
  selected: null,
  products: [],
  focusProduct: params.get('product_id'),
};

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
const money = (value) => (value === null || value === undefined || value === '' ? '—' : `$${value}`);
const num = (value) => (value === null || value === undefined ? '—' : value);

function statusPill(status) {
  const item = STATUS[status] || { label: status, cls: '' };
  return `<span class="pill ${item.cls}">${escapeHtml(item.label)}</span>`;
}

function setNotice(overview) {
  const platform = overview.platform || {};
  const el = $('#notice');
  if (state.ws === 'demo') {
    el.innerHTML = `<strong>demo：G1 的 ${overview.products_count ?? 0} 条演示货盘</strong>。中文标题会被语言闸门拦住（正确行为），` +
      `且多数商品缺市场价；完整 20 条链路请切到 <a href="?ws=g2demo">g2demo</a>。`;
    return;
  }
  el.innerHTML = `<strong>g2demo：20 条演示商品</strong>，验证「草稿 → 22 项预检 → ready → 上传图 → 提交 → 同步」全链路。` +
    ` 平台：<span class="g2-num">${escapeHtml(platform.label || overview.mode || 'sandbox')}</span>。` +
    ` ${escapeHtml(overview.notice || '只写沙箱，不是真实店铺数据')}。`;
}

function renderKpis(overview) {
  const counts = state.rows.reduce((acc, row) => {
    acc[row.status] = (acc[row.status] || 0) + 1;
    return acc;
  }, {});
  const distinctProducts = new Set(state.rows.map((row) => row.product_id));
  $('#k-products').textContent = overview.products_count ?? '—';
  $('#k-listings').textContent = state.rows.length;
  $('#k-without').textContent = `${Math.max(0, (overview.products_count || 0) - distinctProducts.size)} 条商品还没草稿`;
  $('#k-ready').textContent = counts.ready || 0;
  $('#k-live').textContent = counts.live || 0;
  $('#k-live-note').textContent = `${state.rows.filter((x) => x.tiktok_product_id).length} 个 tiktok_product_id`;
  $('#k-rate').textContent = overview.success_rate === null || overview.success_rate === undefined
    ? '—' : `${(overview.success_rate * 100).toFixed(1)}%`;
  const flow = { draft: counts.draft || 0, precheck: counts.precheck || 0, ready: counts.ready || 0,
    submitted: counts.submitted || 0, live: counts.live || 0, rejected: counts.rejected || 0, paused: counts.paused || 0 };
  document.querySelectorAll('[data-flow]').forEach((node) => {
    node.textContent = flow[node.dataset.flow] || 0;
    node.closest('.g2-flow-step')?.classList.toggle('hot', node.dataset.flow === 'ready' && flow.ready > 0);
  });
  $('#mode').textContent = `${overview.platform?.label || '沙箱'} · ${overview.mode || 'sandbox'}`;
  $('#batch-hint').textContent = `草稿 ${flow.draft} · 预检 ${flow.precheck} · ready ${flow.ready} · 在途 ${flow.submitted} · 在线 ${flow.live}`;
}

function filteredRows() {
  const q = ($('#f-q').value || '').trim().toLowerCase();
  const status = $('#f-status').value;
  return state.rows.filter((row) => {
    if (status && row.status !== status) return false;
    if (!q) return true;
    return `${row.id} ${row.product_id} ${row.product_title || ''} ${row.title || ''} ${row.sku || ''}`.toLowerCase().includes(q);
  });
}

function renderList() {
  const rows = filteredRows();
  const host = $('#listing-table');
  if (!state.rows.length) {
    host.innerHTML = '<div class="g2-empty">还没有 Listing。点上方「生成草稿」，或选择商品生成单条。</div>';
    $('#list-hint').textContent = '0 条';
    return;
  }
  const head = `<table class="grid">
    <thead><tr><th style="width:54px">ID</th><th>商品 / 标题</th><th style="width:84px">状态</th><th style="width:118px">Readiness</th><th style="width:54px" class="num">图</th><th style="width:88px">更新</th><th style="width:66px"></th></tr></thead><tbody>`;
  const body = rows.map((row) => {
    const readiness = row.readiness || {};
    const pre = readiness.counts || {};
    const readyText = row.readiness_ready || readiness.ready;
    const readyPill = !Object.keys(readiness).length ? '<span class="g2-dim">未跑</span>'
      : (readyText ? '<span class="pill ok">通过</span>' : '<span class="pill bad">拦住</span>');
    const images = (row.images || []).length || row.image_count || 0;
    return `<tr data-listing="${row.id}" class="listing-row">
      <td><span class="g2-num">#${row.id}</span></td>
      <td><span class="g2-line2">${escapeHtml(row.title || '（无标题）')}</span><span class="note">商品 #${row.product_id} · ${escapeHtml(row.product_title || '—')} · ${escapeHtml(row.sku || '—')}</span></td>
      <td>${statusPill(row.status)}<span class="note">${escapeHtml(row.status_label || '')}</span></td>
      <td>${readyPill}<span class="note">硬错 ${pre.missing ?? row.missing_count ?? 0} · 提醒 ${pre.warn ?? 0}</span></td>
      <td class="num">${images}</td>
      <td><span class="note mono">${fmtTime(row.updated_at).slice(5, 16)}</span></td>
      <td class="c-op"><button class="btn ghost small" data-open="${row.id}" type="button">详情</button></td>
    </tr>`;
  }).join('');
  host.innerHTML = head + body + '</tbody></table>';
  $('#list-hint').textContent = `显示 ${rows.length} / ${state.rows.length} 条`;
  host.querySelectorAll('.listing-row').forEach((tr) => {
    tr.addEventListener('click', (ev) => {
      if (ev.target.closest('button')) return;
      openDetail(Number(tr.dataset.listing));
    });
  });
  host.querySelectorAll('[data-open]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      openDetail(Number(btn.dataset.open));
    });
  });
}

async function loadAll() {
  try {
    const [overview, listings, products] = await Promise.all([
      api(`/api/v1/m3/listing_overview?${wq()}`),
      api(`/api/v1/m3/listing_list?${wq()}&limit=300`),
      api(`/api/v1/m3/selection_products?${wq()}&limit=200`),
    ]);
    state.rows = listings.data;
    state.products = products.data;
    setNotice(overview.data);
    renderKpis(overview.data);
    renderList();
    renderProductPicker();
    if (!state.selected && state.rows.length) {
      const preferred = state.rows.find((x) => String(x.id) === String(params.get('id')));
      if (preferred) openDetail(preferred.id);
    }
  } catch (err) {
    showError($('#listing-table'), err, '读取上架台失败');
  }
}

function renderProductPicker() {
  const pick = $('#product-pick');
  const current = state.focusProduct || '';
  const options = state.products.map((p) => `<option value="${p.id}" ${String(p.id) === String(current) ? 'selected' : ''}>#${p.id} · ${escapeHtml(p.title || '—')}${p.latest_decision ? ` · ${p.latest_decision}` : ''}</option>`).join('');
  pick.innerHTML = `<option value="">从商品生成单条…</option>${options}`;
  if (current) $('#btn-create').textContent = `为 #${current} 生成`;
}

function checkRow(check) {
  const ok = check.ok === true;
  const cls = ok ? 'pass' : (check.level === 'warn' ? 'warn' : 'fail');
  const lv = ok ? '通过' : (check.level === 'warn' ? '提醒' : '拦住');
  return `<div class="g2-check-row ${cls}">
    <span class="lv">${lv}</span>
    <span class="msg"><b>${escapeHtml(check.code || '')}</b> ${escapeHtml(check.message || '')}</span>
    <span class="fix">${escapeHtml(check.fix || '')}</span>
  </div>`;
}

function readinessHtml(listing) {
  const readiness = listing.readiness || {};
  if (!Object.keys(readiness).length) {
    return '<div class="g2-readiness"><div class="g2-readiness-head"><b>提交前预检</b><span>未跑</span></div><div class="g2-empty">先跑预检，系统会返回必填项清单。</div></div>';
  }
  const counts = readiness.counts || {};
  const missing = readiness.missing || [];
  const needPrice = missing.some((m) => /price/i.test(String(m.code || '')));
  return `<div class="g2-readiness">
    <div class="g2-readiness-head"><b>提交前预检</b><span>${readiness.ready ? 'READY' : 'BLOCKED'} · ${counts.passed ?? 0}/${counts.total ?? 0} · 缺 ${missing.length} · 提醒 ${(readiness.warnings || []).length}</span></div>
    ${missing.length ? `<div class="g2-missing">${missing.map((m) => `<span class="m">【${escapeHtml(m.code)}】${escapeHtml(m.label || '')} — ${escapeHtml(m.fix || '')}</span>`).join('')}</div>` : ''}
    ${needPrice ? `<p class="g2-note">价格类缺项按 SOP 链 2 应回选品台补市场价：<a href="/pages/选品台.html?ws=${encodeURIComponent(state.ws)}">回选品定价 →</a></p>` : ''}
    <div class="g2-check-list">${(readiness.checks || []).map(checkRow).join('')}</div>
  </div>`;
}

function eventsHtml(events) {
  if (!events || !events.length) return '<p class="g2-empty">暂无事件</p>';
  return `<div class="g2-events">${events.map((e) => `<div class="g2-event">
    <span class="t">${fmtTime(e.created_at).slice(5, 16)}</span>
    <span class="n">${escapeHtml(e.event || '')}</span>
    <span class="note">${escapeHtml(JSON.stringify(e.detail || {}))}</span>
  </div>`).join('')}</div>`;
}

function imagesHtml(images) {
  if (!images || !images.length) return '<p class="g2-empty">还没有平台图片</p>';
  return `<div class="g2-images">${images.map((img) => `<figure>
    <img src="/api/v1/m3/asset_preview?${wq()}&id=${img.asset_id}" alt="素材 ${img.asset_id}" loading="lazy" />
    <figcaption>${escapeHtml(img.platform_uri || img.status || '')}</figcaption>
  </figure>`).join('')}</div>`;
}

function detailActions(listing) {
  const status = listing.status;
  const readiness = listing.readiness || {};
  const out = [];
  out.push(['editor', '打开编辑页']);
  if (['draft', 'precheck', 'rejected'].includes(status)) out.push(['precheck', '预检 22 项']);
  if (status === 'precheck' && readiness.ready) out.push(['ready', '标记 ready']);
  if (status === 'ready') out.push(['upload', '上传图片'], ['submit', '提交沙箱']);
  if (status === 'ready') out.push(['pause', '暂停']);
  if (status === 'submitted') out.push(['sync', '同步状态']);
  if (status === 'live') out.push(['pause', '暂停']);
  if (status === 'paused') out.push(['reactivate', '回到 ready'], ['draft', '回草稿']);
  return out.map(([act, label]) =>
    `<button class="btn ${act === 'submit' ? '' : 'ghost'} small" data-action="${act}" data-id="${listing.id}" type="button">${label}</button>`).join(' ');
}

async function openDetail(listingId) {
  state.selected = listingId;
  document.querySelectorAll('.listing-row.active').forEach((tr) => tr.classList.remove('active'));
  const row = document.querySelector(`.listing-row[data-listing="${listingId}"]`);
  if (row) row.classList.add('active');
  $('#detail-hint').textContent = `Listing #${listingId}`;
  try {
    const res = await api(`/api/v1/m3/listing_detail?${wq()}&id=${listingId}`);
    const listing = res.data;
    const payload = listing.payload || {};
    const imageList = listing.images || [];
    $('#detail-body').innerHTML = `
      <div class="g2-detail-head">
        <h3>${escapeHtml(listing.title || '（无标题）')}</h3>
        <div class="g2-detail-meta">#${listing.id} · 商品 #${listing.product_id} · ${escapeHtml(listing.sku || '—')} · ${money(payload.price?.amount)} · 库存 ${listing.stock ?? '—'}</div>
        <div class="g2-statusbar" style="margin-top:6px">${statusPill(listing.status)}<span class="note">${escapeHtml(listing.category_path || '未映射类目')}</span></div>
      </div>
      ${readinessHtml(listing)}
      <div class="g2-section">
        <div class="g2-section-head"><h4>已落库 payload</h4><span class="g2-payload-note">payload_json · ${imageList.length} 图</span></div>
        <p class="g2-detail-title">${escapeHtml(payload.title || listing.title || '')}</p>
        <p class="note">${escapeHtml((payload.bullets || []).join(' · '))}</p>
        <div class="g2-kv"><span>类目</span><b>${escapeHtml(payload.category?.path || '—')}</b></div>
        <div class="g2-kv"><span>属性</span><b>${escapeHtml(Object.entries(payload.attributes || {}).map(([k, v]) => `${k}=${v}`).join('；') || '—')}</b></div>
        <div class="g2-kv"><span>平台引用</span><b>${escapeHtml(listing.platform_ref || '—')}</b></div>
        <div class="g2-kv"><span>TikTok 商品 ID</span><b>${escapeHtml(listing.tiktok_product_id || '—')}</b></div>
      </div>
      <div class="g2-section">
        <div class="g2-section-head"><h4>图片</h4><span>asset_preview</span></div>
        ${imagesHtml(imageList)}
      </div>
      <div class="g2-section">
        <div class="g2-section-head"><h4>listing_events</h4><span>${(listing.events || []).length} 条</span></div>
        ${eventsHtml(listing.events)}
      </div>
      <div class="g2-detail-actions">${detailActions(listing)}</div>`;
    document.querySelectorAll('#detail-body [data-action]').forEach((btn) => {
      btn.addEventListener('click', () => act(btn.dataset.action, Number(btn.dataset.id)));
    });
  } catch (err) {
    showError($('#detail-body'), err, '读取 Listing 失败');
  }
}

async function act(action, listingId) {
  const dataset = state.rows.find((x) => x.id === listingId);
  if (action === 'editor') {
    location.href = `/pages/上架编辑.html?ws=${encodeURIComponent(state.ws)}&id=${listingId}`;
    return;
  }
  try {
    if (action === 'precheck') await api(`/api/v1/m3/listing_precheck?${wq()}`, { method: 'POST', body: { listing_id: listingId } });
    if (action === 'ready') await api(`/api/v1/m3/listing_ready?${wq()}`, { method: 'POST', body: { listing_id: listingId } });
    if (action === 'upload') await api(`/api/v1/m3/listing_images_upload?${wq()}`, { method: 'POST', body: { listing_id: listingId } });
    if (action === 'submit') await api(`/api/v1/m3/listing_submit?${wq()}`, { method: 'POST', body: { listing_id: listingId } });
    if (action === 'sync') await api(`/api/v1/m3/listing_sync?${wq()}`, { method: 'POST', body: { listing_id: listingId } });
    if (action === 'pause') await api(`/api/v1/m3/listing_pause?${wq()}`, { method: 'POST', body: { listing_id: listingId } });
    if (action === 'reactivate') await api(`/api/v1/m3/listing_status?${wq()}`, { method: 'POST', body: { listing_id: listingId, target: 'ready' } });
    if (action === 'draft') await api(`/api/v1/m3/listing_status?${wq()}`, { method: 'POST', body: { listing_id: listingId, target: 'draft' } });
    toast(`${action} 完成`, 'ok');
    await loadAll();
    await openDetail(listingId);
  } catch (err) {
    toast(`${err.code || ''} ${err.message || err}｜${err.hint || ''}`, 'bad');
  }
}

async function batch(kind) {
  const map = {
    generate: '/api/v1/m3/listing_batch_generate',
    precheck: '/api/v1/m3/listing_batch_precheck',
    ready: '/api/v1/m3/listing_batch_ready',
    submit: '/api/v1/m3/listing_batch_submit',
    sync: '/api/v1/m3/listing_batch_sync',
  };
  const url = map[kind];
  try {
    const res = await api(url + `?${wq()}`, { method: 'POST', body: {} });
    const d = res.data;
    const summary = kind === 'generate'
      ? `生成 ${d.created} 条，拦截 ${d.blocked} 条`
      : kind === 'precheck'
        ? `预检通过 ${d.passed}，失败 ${d.failed}，异常 ${d.errors}`
        : kind === 'ready'
          ? `进 ready ${d.ready}，跳过 ${d.skipped}`
          : kind === 'submit'
            ? `提交 ${d.submitted}，失败 ${d.failed}`
            : `同步 ${d.synced}，失败 ${d.failed}`;
    toast(summary, d.failed || d.blocked || d.errors ? 'bad' : 'ok');
    await loadAll();
    const first = state.rows.find((x) => x.status !== 'draft');
    if (first) await openDetail(first.id);
  } catch (err) {
    toast(`${err.code || ''} ${err.message || err}｜${err.hint || ''}`, 'bad');
  }
}

function bind() {
  $('#ws').value = state.ws;
  $('#ws').addEventListener('change', () => {
    state.ws = $('#ws').value;
    state.selected = null;
    state.rows = [];
    history.replaceState(null, '', `?ws=${state.ws}`);
    $('#detail-body').innerHTML = '<p class="g2-empty">选择一条 Listing，查看 readiness / payload / 图片 / listing_events。</p>';
    loadAll();
  });
  $('#f-status').addEventListener('change', renderList);
  $('#f-q').addEventListener('input', renderList);
  $('#btn-export').addEventListener('click', async () => {
    try {
      const res = await api(`/api/v1/m3/listing_export?${wq()}`);
      toast(`已导出 ${res.data.rows} 行`, 'ok');
      window.location.href = res.data.url;
    } catch (err) { toast(`${err.code || ''} ${err.message || err}`, 'bad'); }
  });
  $('#btn-batch-gen').addEventListener('click', () => batch('generate'));
  $('#btn-batch-pre').addEventListener('click', () => batch('precheck'));
  $('#btn-batch-ready').addEventListener('click', () => batch('ready'));
  $('#btn-batch-submit').addEventListener('click', () => batch('submit'));
  $('#btn-batch-sync').addEventListener('click', () => batch('sync'));
  $('#btn-create').addEventListener('click', async () => {
    const pid = Number($('#product-pick').value);
    if (!pid) { toast('先选择一个商品', 'bad'); return; }
    try {
      const res = await api(`/api/v1/m3/listing_generate?${wq()}`, { method: 'POST', body: { product_id: pid } });
      toast(`已生成 Listing #${res.data.id}`, 'ok');
      location.href = `/pages/上架编辑.html?ws=${encodeURIComponent(state.ws)}&id=${res.data.id}`;
    } catch (err) {
      toast(`${err.code || ''} ${err.message || err}｜${err.hint || ''}`, 'bad');
    }
  });
  $('#product-pick').addEventListener('change', () => {
    state.focusProduct = $('#product-pick').value;
    $('#btn-create').textContent = state.focusProduct ? `为 #${state.focusProduct} 生成` : '生成单条';
  });
}

bind();
loadAll();
