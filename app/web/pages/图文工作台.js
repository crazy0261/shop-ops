import { api, renderTable, toast, showError, escapeHtml, pill } from '/app.js';

const $ = (sel) => document.querySelector(sel);
const state = {
  products: [], templates: [], groups: [], group: null, overview: null, qaAsset: null,
};

const QA_FALLBACK = [
  ['composition', '构图'], ['ratio_ok', '比例'], ['material_texture', '材质纹理'],
  ['text_correct', '文字正确'], ['no_extras', '无多余物'], ['no_watermark', '无水印/无侵权元素'],
];

function ready(fn) {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn, { once: true });
  else fn();
}

function mountG3Rail() {
  // 顶栏与左侧分区导航统一由 /nav.js 挂载，页面不再追加第二套导航
  return;
}

function qaLabel(key) {
  const item = (state.overview?.qa_checks || []).find((q) => q.key === key);
  return item?.label || (QA_FALLBACK.find(([k]) => k === key)?.[1]) || key;
}

function gapsHtml(gaps) {
  if (!gaps || !gaps.length) return pill('齐全', 'ok');
  return `<span class="tag-row">${gaps.map((g) => pill(g.label || g.field || g, 'warn')).join('')}</span>`;
}

function statusPill(status) {
  const map = { planned: ['可生成', 'ok'], ready: ['已就绪', 'ok'], draft: ['待 QA', 'warn'], blocked: ['阻断', 'bad'],
    generated: ['已生成', 'ok'], mock: ['演示占位', 'warn'], missing: ['缺文件', 'bad'],
    qa_pass: ['QA 通过', 'ok'], qa_fail: ['QA 未过', 'bad'] };
  const [text, kind] = map[status] || [status || '—', ''];
  return pill(text, kind);
}

async function loadOverview() {
  const { data } = await api('/api/v1/m4/overview');
  state.overview = data;
  state.templates = data.templates || [];
  $('#stat-products').textContent = `${data.products} / ${data.test_products}`;
  $('#stat-products-note').textContent = `全部 is_test=1 · 缺口商品 ${data.gaps_products}`;
  $('#stat-gaps').textContent = data.gaps_products;
  $('#stat-groups').textContent = `${data.groups} / ${data.ready_groups}`;
  $('#stat-qa').textContent = `${data.qa_passed} 张 · ${data.qa_rate}%`;
  $('#stat-qa-note').textContent = `W7 图位 ${data.w7_assets} 张 · 媒体库共 ${data.assets} 条`;
  renderTemplates();
}

function renderTemplates() {
  renderTable($('#templates-table'), [
    { header: '序', key: 'seq', class: 'mono-sm' },
    { header: '图位', render: (t) => `<b>${escapeHtml(t.label)}</b><div class="mini mono-sm">${escapeHtml(t.key)}</div>` },
    { header: '可出比例', render: (t) => (t.ratios || []).map((r) => pill(r, 'ink')).join(' ') },
    { header: '必填字段', render: (t) => (t.required?.length ? t.required.map((r) => pill(r.label, 'warn')).join(' ') : pill('无', 'ok')) },
    { header: '规格', render: (t) => `<span class="mono-sm">${escapeHtml(t.spec)}</span>` },
    { header: '用途', render: (t) => `<span class="mini">${escapeHtml(t.purpose)}</span>` },
  ], state.templates);
}

async function loadProducts() {
  const { data } = await api('/api/v1/m4/products');
  const isDemo = (p) => String(p.source_ref || '').startsWith('G3-DEMO');
  state.products = data.slice().sort((a, b) => (isDemo(b) ? 1 : 0) - (isDemo(a) ? 1 : 0) || a.id - b.id);
  renderTable($('#products-table'), [
    { header: 'ID', key: 'id', class: 'mono-sm' },
    { header: '标题', render: (p) => `<b>${escapeHtml(p.title)}</b><div class="mini mono-sm">${escapeHtml(p.source_ref || '')} · ${escapeHtml(p.category_id || '')}</div>` },
    { header: '完整度', render: (p) => `${p.completeness}%` },
    { header: '缺字段', render: (p) => gapsHtml(p.missing) },
    { header: '字段数', key: 'fields_count', class: 'mono-sm' },
    { header: '状态', render: (p) => statusPill(p.status) },
    { header: '', render: (p) => `<button class="btn ghost small" data-pid="${p.id}" type="button">打开</button>` },
  ], state.products, '还没有商品档案：点右上“种演示商品”建两条 is_test=1 演示数据');
  const select = $('#product-select');
  select.innerHTML = state.products.map((p) => `
    <option value="${p.id}">#${p.id} ${escapeHtml(p.title)}${p.missing?.length ? `（缺 ${p.missing.map((m) => m.label).join('、')}）` : ''}</option>`).join('');
  if (!state.products.length) select.innerHTML = '<option value="">（无商品）</option>';
  if (state.group?.content_item?.product_id) select.value = String(state.group.content_item.product_id);
}

async function openProduct(pid) {
  const host = $('#product-detail');
  try {
    const { data } = await api(`/api/v1/m4/product?product_id=${pid}`);
    const p = data.product;
    host.innerHTML = `
      <div class="toolbar" style="margin-bottom:8px">
        <b>#${p.id} ${escapeHtml(p.title)}</b>
        ${pill(`完整度 ${data.completeness}%`, data.completeness >= 90 ? 'ok' : 'warn')}
        ${data.is_test ? pill('is_test=1 演示', 'warn') : pill('非测试数据', 'ink')}
        <span class="mini">来源 ${escapeHtml(p.source_type || '')} / ${escapeHtml(p.source_ref || '')}</span>
      </div>
      ${data.missing.length ? `<div class="alert warn"><span class="ttl">缺字段：${escapeHtml(data.missing.map((m) => m.label).join('、'))}</span>缺字段的图位会被阻断，等 G1 档案补齐再出图；不许 AI 补。</div>` : ''}
      <div id="fields-table"></div>`;
    renderTable($('#fields-table'), [
      { header: '字段 key', key: 'key', class: 'mono-sm' },
      { header: '值', render: (f) => `<b>${escapeHtml(f.value)}</b>` },
      { header: '来源', render: (f) => pill(f.source || '—', f.source === 'manual' ? 'ink' : '') },
      { header: '置信', render: (f) => (f.confidence ?? 1).toFixed?.(2) ?? f.confidence },
    ], data.fields, '没有字段记录：product_fields 为空，先等 G1 的 W4 档案');
  } catch (err) {
    showError(host, err, '商品档案读取失败');
  }
}

async function loadGroups() {
  const { data } = await api('/api/v1/m4/groups');
  state.groups = data;
  $('#group-select').innerHTML = data.length
    ? data.map((g) => `<option value="${g.content_item_id}">#${g.content_item_id} ${escapeHtml(g.product_title || g.title)} · ${g.assets} 张 · QA ${g.qa_passed}/${g.assets}</option>`).join('')
    : '<option value="">（还没有图组）</option>';
  if (state.group?.content_item?.id) $('#group-select').value = String(state.group.content_item.id);
}

async function loadGroup(cid) {
  if (!cid) { toast('还没有图组，先“生成图组”', 'bad'); return; }
  try {
    const { data } = await api(`/api/v1/m4/group?content_item_id=${cid}`);
    state.group = data;
    const item = data.content_item;
    $('#group-meta').innerHTML = `
      <div class="toolbar">
        <b>图组 #${item.id}</b> ${statusPill(item.status)}
        ${item.ai_disclosed ? pill('已标 AI 生成', 'warn') : pill('未标 AI 生成', 'bad')}
        <span class="mini">商品 #${item.product_id} · ${escapeHtml(item.title || '')} · ${escapeHtml(item.created_at || '')}</span>
      </div>`;
    const rows = data.assets || [];
    renderTable($('#assets-table'), [
      { header: '资产ID', render: (a) => `<span class="mono-sm">#${a.asset.id}</span>` },
      { header: '预览', class: 'cover-cell', render: (a) => a.asset.file_exists
        ? `<img class="thumb" src="/api/v1/m4/asset_file?id=${a.asset.id}" alt="素材 ${a.asset.id}" loading="lazy" />`
        : `<div class="thumb-empty">未<br>落盘</div>` },
      { header: '图位 / 文件', render: (a) => `<b>${escapeHtml(a.plan?.template_key || '—')}</b><div class="mini mono-sm">${escapeHtml(a.plan?.filename || a.asset.path || '')}</div>` },
      { header: '规格', render: (a) => escapeHtml(a.plan?.platform || '—') },
      { header: '来源 / pHash', render: (a) => `${pill(a.asset.origin || '—', a.asset.origin === 'generated' ? 'ink' : 'warn')}<div class="mini mono-sm">${escapeHtml(a.asset.phash || '无 pHash')}</div>` },
      { header: 'QA', render: (a) => a.qa
        ? (a.qa.passed ? pill('六项全过', 'ok') : pill('未全过', 'bad')) + `<div class="mini">${escapeHtml(a.qa.reviewer || '')}</div>`
        : pill('未 QA', 'warn') },
      { header: '', render: (a) => `<button class="btn ghost small" data-qa="${a.asset.id}" type="button">QA 这张</button>` },
    ], rows, '这个图组没有素材：看计划里是否全被缺字段阻断');
    await loadEditParents();
  } catch (err) {
    showError($('#assets-table'), err, '图组读取失败');
  }
}

async function loadEditParents() {
  let rows = [];
  try {
    rows = (await api('/api/v1/m4/assets')).data;
  } catch (err) { rows = []; }
  const pid = state.group?.content_item?.product_id;
  const select = $('#edit-parent');
  const usable = rows.filter((a) => a.file_exists && (a.kind === 'base' || !pid || a.product_id === pid));
  select.innerHTML = usable.length
    ? usable.map((a) => `<option value="${a.id}">#${a.id} ${escapeHtml(a.kind)} · ${escapeHtml(a.path.split('/').pop())}${a.qa_passed ? '（已 QA）' : ''}</option>`).join('')
    : '<option value="">（无本地父图：演示模式生成的图没有落盘，先在真实通道生成或上传）</option>';
}

async function doPlan() {
  const pid = Number($('#product-select').value);
  const platform = $('#platform-select').value;
  if (!pid) { toast('先选商品', 'bad'); return; }
  const alertHost = $('#plan-alert');
  alertHost.innerHTML = '';
  try {
    const { data } = await api('/api/v1/m4/plan', { method: 'POST', body: { product_id: pid, platform } });
    const planned = data.plans.filter((p) => p.status === 'planned').length;
    alertHost.innerHTML = data.plans.every((p) => p.status === 'planned')
      ? `<div class="alert ok"><span class="ttl">5 个图位都可生成</span>闸门全过；点“生成图组”才会调 core/llm.py。</div>`
      : `<div class="alert warn"><span class="ttl">${planned}/${data.plans.length} 个图位可生成，其余被缺字段或闸门阻断</span>阻断项在表里逐条列出；补字段或改提示词后再来，不许绕过。</div>`;
    renderTable($('#plan-table'), [
      { header: '序', key: 'seq', class: 'mono-sm' },
      { header: '图位', render: (p) => `<b>${escapeHtml(p.label)}</b><div class="mini mono-sm">${escapeHtml(p.template_key)}</div>` },
      { header: '状态', render: (p) => statusPill(p.status) },
      { header: '缺口', render: (p) => gapsHtml(p.gaps) },
      { header: '闸门', render: (p) => p.guard?.pass ? pill('过', 'ok') : `<span class="violations-inline">${(p.guard?.violations || []).map((v) => `<div class="v"><span class="code">${escapeHtml(v.code)}</span> ${escapeHtml(v.message)}<div class="fix">修：${escapeHtml(v.fix || '')}</div></div>`).join('')}</span>` },
      { header: '文件', render: (p) => `<span class="mono-sm">${escapeHtml(p.filename)}</span><div class="mini">${p.width}×${p.height}</div>` },
      { header: '提示词', class: 'prompt-cell', render: (p) => p.prompt
        ? `<details><summary>展开</summary><pre>${escapeHtml(p.prompt)}</pre></details>`
        : '<span class="mini">未生成：先补缺口</span>' },
    ], data.plans);
  } catch (err) {
    showError(alertHost, err, '出图计划失败');
  }
}

async function doGenerate() {
  const pid = Number($('#product-select').value);
  const platform = $('#platform-select').value;
  if (!pid) { toast('先选商品', 'bad'); return; }
  const btn = $('#generate-btn');
  btn.disabled = true;
  try {
    const { data } = await api('/api/v1/m4/generate', { method: 'POST', body: { product_id: pid, platform } });
    if (!data.created) {
      $('#plan-alert').innerHTML = `<div class="alert warn"><span class="ttl">一张都没生成</span>${escapeHtml(data.hint || '')}</div>`;
      await doPlan();
      await loadOverview(); await loadGroups();
      return;
    }
    toast(`图组 #${data.content_item_id} 已建，${data.asset_ids.length} 张${data.mock ? '（演示占位，未落盘）' : ''}`, data.mock ? '' : 'ok');
    $('#plan-alert').innerHTML = `<div class="alert ok"><span class="ttl">图组 #${data.content_item_id} 已建：${data.asset_ids.length} 张</span>
      模型通道=${data.mock ? 'mock 演示（占位、不落盘）' : '真实'}；${escapeHtml(data.ai_disclosure?.text || '')}。
      ${data.violations?.length ? `闸门另有 ${data.violations.length} 条提示，见计划表。` : '下一步逐张六项 QA。'}</div>`;
    await loadOverview(); await loadGroups();
    $('#group-select').value = String(data.content_item_id);
    await loadGroup(data.content_item_id);
    await doPlan();
  } catch (err) {
    showError($('#plan-alert'), err, '生成被拦');
  } finally { btn.disabled = false; }
}

function openQa(assetId) {
  state.qaAsset = assetId;
  const checks = state.overview?.qa_checks?.length ? state.overview.qa_checks : QA_FALLBACK.map(([key, label]) => ({ key, label }));
  $('#qa-checks').innerHTML = checks.map((c) => `
    <label><input type="checkbox" data-check="${escapeHtml(c.key)}" /> ${escapeHtml(c.label)}</label>`).join('');
  $('#qa-title').textContent = `六项 QA · 素材 #${assetId}`;
  $('#qa-reviewer').value = '';
  $('#qa-note').value = '';
  $('#qa-form').hidden = false;
  $('#qa-alert').innerHTML = '';
  $('#qa-form').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

async function submitQa() {
  if (!state.qaAsset) return;
  const checks = {};
  document.querySelectorAll('#qa-checks input[data-check]').forEach((input) => { checks[input.dataset.check] = input.checked; });
  const reviewer = $('#qa-reviewer').value.trim();
  if (!reviewer) { showError($('#qa-alert'), { message: '复核人必填', hint: '写真实姓名或工号；不许匿名放行' }, 'QA 被拦'); return; }
  try {
    const { data } = await api('/api/v1/m4/qa', { method: 'POST', body: { asset_id: state.qaAsset, checks, reviewer, note: $('#qa-note').value } });
    $('#qa-alert').innerHTML = data.passed
      ? `<div class="alert ok"><span class="ttl">六项全过，已记 QA #${data.qa_id}</span>图组状态：${data.group_status === 'ready' ? 'ready（可导出）' : '仍有素材未过，继续 QA'}。</div>`
      : `<div class="alert warn"><span class="ttl">未通过，素材不能入库</span>按未过项重做；不许改勾选放行。</div>`;
    if (data.passed) $('#qa-form').hidden = true;
    await loadOverview();
    await loadGroups();
    await loadGroup(data.content_item_id || state.group?.content_item?.id);
  } catch (err) {
    showError($('#qa-alert'), err, 'QA 被拦');
  }
}

async function doExport() {
  const cid = Number($('#group-select').value);
  if (!cid) { toast('先选图组', 'bad'); return; }
  try {
    const { data } = await api(`/api/v1/m4/export_group?content_item_id=${cid}`);
    const pid = data.list_csv.split('/').slice(-2, -1)[0];
    const nameOf = (path) => path.split('/').pop();
    $('#group-meta').innerHTML += `
      <div class="alert ok" style="margin-top:10px">
        <span class="ttl">已导出：${escapeHtml(data.dir)}</span>
        真实文件 ${data.copied.length} 个；缺文件 ${data.missing.length} 个（演示占位会在清单里标“数据缺失”）。
        <div class="toolbar" style="margin-top:8px">
          <a class="btn ghost small" href="/api/v1/m4/export_file?product_id=${pid}&name=${encodeURIComponent(nameOf(data.list_csv))}">下载图组清单 CSV</a>
          <a class="btn ghost small" href="/api/v1/m4/export_file?product_id=${pid}&name=${encodeURIComponent(nameOf(data.prompt_csv))}">下载提示词书 CSV</a>
        </div>
        <div class="mini" style="margin-top:6px">${escapeHtml(data.note || '')}</div>
      </div>`;
    toast('导出完成', 'ok');
  } catch (err) {
    showError($('#group-meta'), err, '导出失败');
  }
}

async function doEdit() {
  const aid = Number($('#edit-parent').value);
  const region = $('#edit-region').value.trim();
  const promptText = $('#edit-prompt').value.trim();
  if (!aid) { showError($('#edit-result'), { message: '没有本地父图', hint: '演示模式生成的图是占位记录；先配真实通道生成，或换一张有本地文件的图' }, '改图被拦'); return; }
  if (!region) { showError($('#edit-result'), { message: '必须指定只改哪一块', hint: '例如“只替换背景为浅灰影棚”' }, '改图被拦'); return; }
  try {
    const { data } = await api('/api/v1/m4/edit', { method: 'POST', body: { parent_asset_id: aid, region, prompt: promptText } });
    $('#edit-result').innerHTML = data.pass
      ? `<div class="alert ok"><span class="ttl">替换式改图已提交：新素材 #${data.asset_id ?? '—'}（${escapeHtml(data.status || '')}）</span>
          ${data.path ? `文件：<span class="mono-sm">${escapeHtml(data.path)}</span>` : '演示模式：只登记占位，不落盘。'}
          <div class="mini">严格替换：只改“${escapeHtml(region)}”；其余像素/构图/比例/材质保持不变。</div></div>`
      : `<div class="alert warn"><span class="ttl">闸门未过，未提交</span>${(data.violations || []).map((v) => `${escapeHtml(v.code)}：${escapeHtml(v.message)}`).join('；')}</div>`;
    if (data.pass) { await loadOverview(); await loadEditParents(); }
  } catch (err) {
    showError($('#edit-result'), err, '改图被拦');
  }
}

function bind() {
  $('#seed-demo').addEventListener('click', async () => {
    try {
      const { data } = await api('/api/v1/m4/seed_demo', { method: 'POST', body: {} });
      toast(`演示商品：新建 ${data.created.length}，已存在 ${data.skipped.length}`, 'ok');
      await loadProducts(); await loadOverview(); await loadEditParents();
    } catch (err) { showError($('#product-detail'), err, '种演示商品失败'); }
  });
  $('#reload-products').addEventListener('click', () => { loadProducts(); loadOverview(); });
  $('#products-table').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-pid]');
    if (btn) openProduct(Number(btn.dataset.pid));
  });
  $('#plan-btn').addEventListener('click', doPlan);
  $('#generate-btn').addEventListener('click', doGenerate);
  $('#load-group').addEventListener('click', () => loadGroup(Number($('#group-select').value)));
  $('#group-select').addEventListener('change', () => loadGroup(Number($('#group-select').value)));
  $('#export-group').addEventListener('click', doExport);
  $('#assets-table').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-qa]');
    if (btn) openQa(Number(btn.dataset.qa));
  });
  $('#qa-cancel').addEventListener('click', () => { $('#qa-form').hidden = true; });
  $('#qa-submit').addEventListener('click', submitQa);
  $('#edit-btn').addEventListener('click', doEdit);
  $('#product-select').addEventListener('change', (ev) => {
    const p = state.products.find((x) => String(x.id) === ev.target.value);
    if (p) openProduct(p.id);
  });
}

ready(async () => {
  mountG3Rail();
  bind();
  try {
    await loadOverview();
  } catch (err) { showError($('#templates-table'), err, '总览读取失败'); }
  try {
    await loadProducts();
  } catch (err) { showError($('#products-table'), err, '商品读取失败'); }
  try {
    await loadGroups();
  } catch (err) { showError($('#group-select'), err, '图组读取失败'); }
  if (state.groups.length) await loadGroup(state.groups[0].content_item_id);
  else await loadEditParents();
  if (state.products.length) openProduct(state.products[0].id);
});
