import {
  api, qs, esc, toast, fail, fmt, num, pct, rightsBadge, statusBadge,
  aspectClass, imageMarkup, WS,
} from '/pages/p3.js';

const state = {
  context: null,
  products: [],
  accounts: [],
  productId: null,
  account: '',
  tab: 'assets',
  selectedBases: [],
  selectedAssets: new Set(),
  qaAssetId: null,
  lastBatch: null,
  health: null,
};

const FIELD_LABELS = {
  title: '标题', dimension: '尺寸', material: '材质', capacity: '容量',
  color: '颜色', weight: '重量', load: '承重', voltage: '电压', power: '功率',
};

function globalError(err) {
  const node = qs('#global-error');
  if (!err) { node.style.display = 'none'; node.innerHTML = ''; return; }
  node.style.display = ''; node.innerHTML = fail(err);
}
function boxError(id, err) {
  const node = qs(`#${id}`);
  if (!node) return;
  if (!err) { node.style.display = 'none'; node.innerHTML = ''; return; }
  node.style.display = ''; node.innerHTML = fail(err);
}

function productOptions(products, selected) {
  return products.map(p => `<option value="${esc(p.id)}" ${String(p.id) === String(selected) ? 'selected' : ''}>#${esc(p.id)} · ${esc(p.title)}${p.image_ready ? '' : '（档案缺字段）'}</option>`).join('');
}

function accountOptions(accounts, selected) {
  return accounts.map(a => `<option value="${esc(a.handle)}" ${a.handle === selected ? 'selected' : ''}>${esc(a.handle)} · ${esc(a.platform)}${a.label && a.label !== a.handle ? ' · ' + esc(a.label) : ''}</option>`).join('');
}

function renderProduct(product) {
  if (!product) return;
  qs('#product-note').innerHTML = `#${esc(product.id)} · <b>${esc(product.title)}</b> · 完整度 ${esc(product.completeness)}% · ${product.image_ready ? '<span class="p3-pill ok">可出图</span>' : '<span class="p3-pill danger">缺关键字段</span>'}`;
  const attrs = product.attrs || {};
  const keys = Object.keys(attrs).filter(k => ['title','dimension','material','capacity','color','weight','load'].includes(k));
  qs('#product-fields').innerHTML = (keys.length ? keys : Object.keys(attrs)).map(k => {
    const a = attrs[k] || {};
    return `<div class="p3-field"><div class="k">${esc(FIELD_LABELS[k] || k)}</div><div class="v">${esc(a.value ?? '—')}</div><div class="src">${esc(a.source || '来源未标')} · 置信 ${esc(a.confidence ?? '—')}</div></div>`;
  }).join('');
  const gaps = product.gaps || [];
  qs('#product-gaps').innerHTML = gaps.length
    ? `<div class="p3-missing"><b>缺字段（不进提示词、不补造）</b><br>${gaps.map(g => `· ${esc(g.label)}：${esc(g.fix)}`).join('<br>')}</div>`
    : `<div class="p3-pill ok">关键字段齐全；参数仍以商品档案为准</div>`;
}

function baseCard(base, kind) {
  const selected = state.selectedBases.includes(base.base_key);
  const cls = [base.selectable ? '' : 'disabled', selected ? 'selected' : '', base.used ? 'used' : ''].filter(Boolean).join(' ');
  const rights = base.rights_status ? rightsBadge(base.rights_status) : '';
  const reason = base.used ? '已用（底图一生一次）' : (base.blocked_reason || (!base.selectable ? '不可选' : ''));
  const warn = base.warning ? `<div class="ribbon">${esc(base.warning)}</div>` : '';
  const file = base.file_url || (base.asset_id ? `/api/v1/m5/asset_file?id=${base.asset_id}` : '');
  return `<div class="p3-base-card ${cls}" data-base="${esc(base.base_key)}" data-kind="${esc(kind)}">
    <div class="media ratio-11">${imageMarkup({ file_url: file, mock: false }, { alt: base.post_id || base.filename || base.base_key })}</div>
    <div class="body">
      <b>${esc(base.post_id || base.filename || base.base_key)}</b>
      <div class="muted">#${esc(base.asset_id || base.ref_item_id || '—')} · ${esc(base.aspect_label || '')}</div>
      <div style="margin-top:4px;display:flex;gap:4px;flex-wrap:wrap">${rights}${base.structure_only ? '<span class="p3-pill ref">只拆结构</span>' : ''}</div>
      <div class="chkline"><input type="checkbox" ${selected ? 'checked' : ''} ${base.selectable ? '' : 'disabled'}><span>${esc(reason || '可选')}</span></div>
      ${warn}
    </div>
  </div>`;
}

function renderBases() {
  if (!state.context) return;
  const list = state.tab === 'refs' ? (state.context.reference_bases || []) : (state.context.bases || []);
  const root = qs('#base-grid');
  if (!list.length) {
    root.innerHTML = `<div class="p3-empty" style="grid-column:1/-1">${state.tab === 'refs' ? '参考库还没有落本地图；先去 Instagram 参考库采集。' : '这个商品没有商品素材底图。先在商品档案上传自有实拍，不生成演示底图冒充。'}</div>`;
  } else {
    root.innerHTML = list.map(b => baseCard(b, state.tab)).join('');
    root.querySelectorAll('.p3-base-card').forEach(card => {
      const base = list.find(b => b.base_key === card.dataset.base);
      if (!base) return;
      card.addEventListener('click', ev => {
        if (ev.target.tagName === 'INPUT') return;
        toggleBase(base);
      });
      const chk = card.querySelector('input');
      if (chk) chk.addEventListener('change', () => toggleBase(base));
    });
  }
  qs('#base-count').textContent = `已选 ${state.selectedBases.length} / 3`;
  qs('#tab-assets').className = `p3-btn small ${state.tab === 'assets' ? '' : 'ghost'}`;
  qs('#tab-refs').className = `p3-btn small ${state.tab === 'refs' ? '' : 'ghost'}`;
  qs('#ref-rule').textContent = state.tab === 'refs' ? '参考图 = structure_only，不把像素送模型' : '商品素材才可作为真实视觉底图';
}

function toggleBase(base) {
  if (!base.selectable) { toast(base.used ? '这张底图已经用过，不能二次进入生成任务' : (base.blocked_reason || '底图不可选'), 'warn'); return; }
  const i = state.selectedBases.indexOf(base.base_key);
  if (i >= 0) state.selectedBases.splice(i, 1);
  else {
    if (state.selectedBases.length >= 3) { toast('每批最多 3 张底图', 'warn'); return; }
    state.selectedBases.push(base.base_key);
  }
  renderBases(); updateBatchHint();
}

function renderThread() {
  const t = state.context?.thread;
  const stateNode = qs('#thread-state');
  if (!t) {
    stateNode.innerHTML = `<div class="p3-danger-note">这个商品×账号还没有风格线程。点“绑定对话”建立固定风格；同一商品同账号后续批次复用。</div>`;
    qs('#thread-detail').innerHTML = '';
    return;
  }
  stateNode.innerHTML = t.stale
    ? `<div class="p3-danger-note"><b>线程 stale</b>：${esc(t.stale_reason || '商品档案已更新')}。必须重新 bind，旧批次仍可查。</div>`
    : `<div class="p3-pill ok">线程 active</div> <span class="note">同一个商品×账号的批次共用这套风格，不因换批漂移。</span>`;
  const style = t.style || {};
  qs('#thread-detail').innerHTML = `
    <div class="p3-mini-panel"><div class="k">对话 / conversation</div><div class="v">${esc(t.conversation_id)}</div><div class="note">${esc(t.conversation_url || '')}</div></div>
    <div class="p3-mini-panel"><div class="k">风格参数（固定）</div><div class="v">${esc(style.lighting || '—')}</div><div class="note">${esc(style.background || '')} / ${esc(style.lens || '')}</div></div>
    <div class="p3-mini-panel"><div class="k">配色</div><div class="v">${esc((style.palette || []).join(' · ') || '—')}</div><div class="note">${esc(style.post || '')}</div></div>
    <div class="p3-mini-panel"><div class="k">负面词</div><div class="v">${esc(style.negative || '—')}</div><div class="note">不变；有需要请新建线程</div></div>`;
}

function renderBatches() {
  const root = qs('#batch-list');
  const batches = state.context?.batches || [];
  const cards = [];
  if (state.lastBatch) cards.push(batchCard(state.lastBatch, true));
  cards.push(...batches.filter(b => !state.lastBatch || b.id !== state.lastBatch.id).map(b => batchCard(b, false)));
  root.innerHTML = cards.join('') || `<div class="p3-empty">还没有图批。选 2–3 张底图、绑定风格线程后创建。</div>`;
}

function batchCard(batch, full) {
  const p = batch.progress || {};
  const total = Number(p.total || batch.total || 0);
  const done = Number(p.done ?? batch.done ?? 0);
  const failed = Number(p.failed ?? batch.failed ?? 0);
  const width = total ? Math.round((done + failed) / total * 100) : 0;
  const gens = batch.generations || [];
  return `<div class="p3-batch">
    <div class="head"><b>图批 #${esc(batch.id)}</b> ${statusBadge(batch.status)}
      <span class="p3-pill">${esc(batch.model || '—')}</span>
      ${batch.mock ? '<span class="p3-pill danger">mock 占位</span>' : ''}
      <span class="p3-pill">提示词 v${esc(batch.prompt_version_id || '—')}</span>
      <span class="spacer"></span>
      <span class="note">${done} 成功 / ${failed} 失败 / ${total} 张</span></div>
    <div class="p3-progress" style="margin-top:7px"><i style="width:${width}%"></i></div>
    <div class="gen-grid">${gens.map(g => {
      const a = g.asset || {};
      return `<div class="gen">
        <div class="media ratio-11">${imageMarkup(a, { alt: '生成图' })}</div>
        <div class="body"><div class="p">gen #${esc(g.id)} · ${esc(g.status)}</div>
          ${a.mock ? '<div class="mock">mock：无真实文件</div>' : `<div>${statusBadge(a.status)}</div>`}
          <div>${esc(g.base_key || '')}</div></div>
      </div>`;
    }).join('') || (batch.results || []).map(r => `<div class="gen"><div class="body"><div class="p">${esc(r.base_key)}</div><div>${esc(r.status)}${r.mock ? ' · mock' : ''}</div><div>${r.error ? esc(r.error) : ''}</div></div></div>`).join('')}</div>
    ${full && gens.some(g => g.mock) ? '<div class="p3-note" style="margin-top:7px">mock 只用于联调：没有真实像素，不能 QA、不能进 ready、不能发布。</div>' : ''}
  </div>`;
}

function renderAssets(assets) {
  const root = qs('#assets');
  const shown = assets.filter(a => a.origin === 'generated' || a.origin === 'edited' || ['qa_pending','qa_passed','qa_failed','ready','published'].includes(a.status));
  const picked = shown.filter(a => state.selectedAssets.has(a.id));
  qs('#batch-hint').textContent = `${shown.length} 张生成/改图资产 · 已选 ${picked.length} 张进组`;
  if (!shown.length) {
    root.innerHTML = `<div class="p3-empty" style="grid-column:1/-1">还没有生成资产。先在 04 创建图批。</div>`;
    return;
  }
  root.innerHTML = shown.map(a => {
    const canPick = ['qa_passed','ready'].includes(a.status) && !a.mock && Number(a.ai_disclosed) === 1;
    return `<div class="p3-asset ${esc(a.status)}">
      <div class="media ratio-11">${imageMarkup(a, { alt: a.filename || '资产' })}</div>
      <div class="body">
        <b>#${esc(a.id)} ${esc(a.mock ? 'mock 占位' : (a.filename || ''))}</b>
        <div class="muted">${statusBadge(a.status)} ${rightsBadge(a.rights_status)} ${a.ai_disclosed ? '<span class="p3-pill ok">AI 披露</span>' : '<span class="p3-pill danger">缺 AI 披露</span>'}</div>
        <div class="muted">批次 ${esc(a.batch_id || '—')} · ${esc(a.width || '?')}×${esc(a.height || '?')}</div>
        <div class="actions">
          <button class="p3-btn ghost tiny" data-qa="${esc(a.id)}" type="button" ${a.mock ? 'disabled' : ''}>六项 QA</button>
          <button class="p3-btn ghost tiny" data-parent="${esc(a.id)}" type="button" ${a.mock ? 'disabled' : ''}>设为改图父图</button>
          <label style="display:flex;gap:3px;align-items:center;font-size:10px;color:var(--muted)"><input type="checkbox" data-pick="${esc(a.id)}" ${canPick ? '' : 'disabled'} ${state.selectedAssets.has(a.id) ? 'checked' : ''}>进组</label>
        </div>
      </div>
    </div>`;
  }).join('');
  root.querySelectorAll('[data-qa]').forEach(btn => btn.addEventListener('click', () => openQA(Number(btn.dataset.qa), shown)));
  root.querySelectorAll('[data-parent]').forEach(btn => btn.addEventListener('click', () => setEditParent(Number(btn.dataset.parent), shown)));
  root.querySelectorAll('[data-pick]').forEach(chk => chk.addEventListener('change', () => {
    const id = Number(chk.dataset.pick);
    if (chk.checked) state.selectedAssets.add(id); else state.selectedAssets.delete(id);
    renderAssets(assets);
  }));
  qs('#edit-parent').innerHTML = `<option value="">选一张 qa_passed / ready 父图</option>` + shown
    .filter(a => ['qa_passed','ready'].includes(a.status) && !a.mock)
    .map(a => `<option value="${esc(a.id)}">#${esc(a.id)} ${esc(a.filename || '')}</option>`).join('');
  if (!state.qaAssetId) renderQAIdle();
}

function renderQAIdle() {
  const checks = [
    ['subject_ok', '主体正确'], ['ratio_ok', '尺寸比例'], ['text_ok', '文字无错'],
    ['material_ok', '材质可信'], ['compliance_ok', '合规无违禁'], ['product_match', '与商品一致'],
  ];
  qs('#qa-panel').innerHTML = `<div class="p3-qa-box">
    <h4>六项 QA · 待复核</h4>
    <div class="p3-qa-checks">${checks.map(([k, label]) => `<label><input type="checkbox" disabled>${esc(label)}</label>`).join('')}</div>
    <div class="qa-actions"><span class="hint" style="font-size:10px;color:var(--muted)">点资产卡里的“六项 QA”开始；六项全过才 qa_passed。mock 无真实像素，按钮禁用，避免假通过。</span></div>
  </div>`;
}

function openQA(assetId, assets) {
  const asset = assets.find(a => Number(a.id) === Number(assetId));
  state.qaAssetId = assetId;
  const root = qs('#qa-panel');
  if (!asset) { root.innerHTML = ''; return; }
  const checks = [
    ['subject_ok', '主体正确'], ['ratio_ok', '尺寸比例'], ['text_ok', '文字无错'],
    ['material_ok', '材质可信'], ['compliance_ok', '合规无违禁'], ['product_match', '与商品一致'],
  ];
  root.innerHTML = `<div class="p3-qa-box">
    <h4>六项 QA · 资产 #${esc(asset.id)}</h4>
    <div class="p3-qa-checks">${checks.map(([k, label]) => `<label><input type="checkbox" class="qa-check" value="${k}" ${asset.qa?.checks?.[k] ? 'checked' : ''}>${esc(label)}</label>`).join('')}</div>
    <div class="qa-actions">
      <input id="qa-reviewer" type="text" placeholder="复核人（必填）" value="${esc(asset.qa?.reviewer || '')}" />
      <input id="qa-note" type="text" placeholder="备注（可空）" style="width:220px" value="${esc(asset.qa?.note || '')}" />
      <button class="p3-btn" id="qa-submit" type="button">提交 QA</button>
      <button class="p3-btn ghost" id="qa-close" type="button">收起</button>
      <span class="hint" style="font-size:10px;color:var(--muted)">六项必须逐项 true/false；全过才 qa_passed。AI 不能自己签名。</span>
    </div>
    <div class="p3-error" id="qa-box-error" style="display:none"></div>
  </div>`;
  qs('#qa-close').addEventListener('click', () => { root.innerHTML = ''; state.qaAssetId = null; });
  qs('#qa-submit').addEventListener('click', async () => {
    const checkNodes = root.querySelectorAll('.qa-check');
    const checksMap = {};
    checkNodes.forEach(n => { checksMap[n.value] = n.checked; });
    const missing = checks.filter(([k]) => !(k in checksMap));
    if (missing.length) { boxError('qa-box-error', { code: 'E_QA_MISSING', message: '六项勾选缺失' }); return; }
    try {
      const data = await api('/qa', { method: 'POST', body: { asset_id: asset.id, checks: checksMap, reviewer: qs('#qa-reviewer').value.trim(), note: qs('#qa-note').value.trim() } });
      toast(`QA ${data.passed ? '通过' : '未通过'} → ${data.status}`, data.passed ? 'ok' : 'warn');
      await refreshAssetsAndContext();
      root.innerHTML = '';
    } catch (err) { boxError('qa-box-error', err); }
  });
}

function setEditParent(assetId, assets) {
  const sel = qs('#edit-parent');
  if (sel) sel.value = String(assetId);
  const parent = assets.find(a => Number(a.id) === Number(assetId));
  if (parent && !parent.mock) {
    toast(`父图已设为 #${assetId}；只改局部区域`, 'ok');
    qs('#edit-prompt').focus();
  }
}

function renderSets(sets) {
  const root = qs('#set-list');
  if (!sets.length) {
    root.innerHTML = `<div class="p3-empty">还没有图组。QA 过的成品至少 2 张，确认版权后才能建组。</div>`;
    return;
  }
  root.innerHTML = sets.map(set => `<div class="p3-set" data-set="${esc(set.id)}">
    <div class="head"><b>#${esc(set.id)} ${esc(set.title || ('图组 p' + set.product_id))}</b>
      ${statusBadge(set.status)} <span class="p3-pill">商品 #${esc(set.product_id)}</span>
      <span class="p3-pill ok">AI 披露 ${esc(set.ai_disclosure?.text || 'AI 生成')}</span>
      <span class="spacer"></span><span class="note">封面 #${esc(set.hero_asset_id)}</span></div>
    <div class="strip">${(set.assets || []).map(a => `<div class="cell">
      <div class="ord">${esc(a.ordinal + 1)} · ${esc(a.role)}</div>
      <div class="media ratio-45">${imageMarkup({ file_url: a.path && !String(a.path).startsWith('mock://') ? `/api/v1/m5/asset_file?id=${a.id}` : '', mock: String(a.path).startsWith('mock://') }, { alt: a.filename })}</div>
      <div class="cap">${statusBadge(a.status)} ${esc(a.filename || '')}</div>
      <div class="reorder"><button class="p3-btn ghost tiny" data-up="${esc(set.id)}:${esc(a.asset_id)}" type="button">上移</button><button class="p3-btn ghost tiny" data-down="${esc(set.id)}:${esc(a.asset_id)}" type="button">下移</button></div>
    </div>`).join('') || '<div class="empty">无资产</div>'}</div></div>`).join('');
  root.querySelectorAll('[data-up],[data-down]').forEach(btn => btn.addEventListener('click', async () => {
    const [setId, assetId] = (btn.dataset.up || btn.dataset.down).split(':').map(Number);
    const set = sets.find(s => Number(s.id) === setId); if (!set) return;
    const ids = set.assets.map(a => Number(a.asset_id));
    const i = ids.indexOf(assetId);
    const j = btn.dataset.up ? i - 1 : i + 1;
    if (i < 0 || j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    try { await api('/set_reorder', { method: 'POST', body: { set_id: setId, asset_ids: ids } }); await refreshAssetsAndContext(); }
    catch (err) { boxError('set-error', err); }
  }));
}

async function loadContext({ keepSelection = false } = {}) {
  globalError(null);
  const params = new URLSearchParams();
  if (state.productId) params.set('product_id', state.productId);
  if (state.account) params.set('account', state.account);
  try {
    const data = await api(`/studio/context?${params}`);
    state.context = data;
    state.products = data.products || [];
    state.accounts = data.accounts || [];
    state.productId = data.product?.id || null;
    state.account = data.account_handle || '';
    if (!keepSelection) state.selectedBases = [];
    else state.selectedBases = state.selectedBases.filter(k =>
      [...(data.bases || []), ...(data.reference_bases || [])].some(b => b.base_key === k && b.selectable));
    qs('#product-select').innerHTML = productOptions(state.products, state.productId);
    qs('#account-select').innerHTML = accountOptions(state.accounts, state.account);
    renderProduct(data.product);
    renderThread();
    renderBases();
    renderBatches();
    renderSets(data.sets || []);
    updateBatchHint();
    await loadAssets();
  } catch (err) { globalError(err); }
}

async function loadAssets() {
  if (!state.productId) { qs('#assets').innerHTML = `<div class="p3-empty" style="grid-column:1/-1">先选商品。</div>`; return; }
  try {
    const data = await api(`/assets?product_id=${encodeURIComponent(state.productId)}`);
    renderAssets(data.assets || []);
  } catch (err) { globalError(err); }
}

async function refreshAssetsAndContext() {
  await loadContext({ keepSelection: true });
}

function updateBatchHint() {
  const t = state.context?.thread;
  const n = state.selectedBases.length;
  let text = `${n} 张底图`;
  if (n < 2 || n > 3) text += ' · 需 2–3 张';
  else if (!t) text += ' · 先绑定风格线程';
  else if (t.stale) text += ' · 线程 stale，先重绑';
  else text += ' · 可创建图批';
  qs('#batch-hint').textContent = text;
  qs('#btn-batch').disabled = !(n >= 2 && n <= 3 && t && !t.stale);
}

async function createBatch() {
  boxError('batch-error', null);
  const t = state.context?.thread;
  if (!state.productId) return;
  if (!t) { boxError('batch-error', { code: 'E_THREAD', message: '先绑定风格线程' }); return; }
  if (t.stale) { boxError('batch-error', { code: 'E_THREAD_STALE', message: '线程 stale，重新 bind 后再生成' }); return; }
  if (state.selectedBases.length < 2 || state.selectedBases.length > 3) { boxError('batch-error', { code: 'E_BASE_COUNT', message: '底图必须 2–3 张' }); return; }
  const btn = qs('#btn-batch'); btn.disabled = true; btn.textContent = '生成中…';
  try {
    const batch = await api('/studio/batch_create', { method: 'POST', body: {
      product_id: state.productId, account_handle: state.account,
      bases: state.selectedBases, ratio: qs('#batch-ratio').value,
      prompt: qs('#batch-prompt').value.trim() || null,
    } });
    state.lastBatch = batch;
    toast(`图批 #${batch.id} · ${batch.status} · ${batch.done}/${batch.total}`, batch.failed ? 'warn' : 'ok');
    state.selectedBases = [];
    await refreshAssetsAndContext();
    renderBatches();
  } catch (err) { boxError('batch-error', err); }
  finally { btn.disabled = false; btn.textContent = '创建图批并生成'; }
}

async function submitEdit() {
  boxError('edit-error', null);
  const parentId = Number(qs('#edit-parent').value);
  if (!parentId) { boxError('edit-error', { code: 'E_PARENT', message: '先选一张 qa_passed / ready 父图' }); return; }
  const region = {
    x: Number(qs('#edit-x').value), y: Number(qs('#edit-y').value),
    w: Number(qs('#edit-w').value), h: Number(qs('#edit-h').value),
  };
  if ([region.x, region.y, region.w, region.h].some(v => !Number.isFinite(v))) {
    boxError('edit-error', { code: 'E_REGION', message: 'region 四个数字必填（0–1）' }); return;
  }
  const prompt = qs('#edit-prompt').value.trim();
  if (!prompt) { boxError('edit-error', { code: 'E_PROMPT', message: '写清局部改图要求' }); return; }
  try {
    const data = await api('/edit', { method: 'POST', body: { parent_asset_id: parentId, region, prompt } });
    toast(`改图完成：资产 #${data.asset.id}，父图 #${parentId}`, data.asset.mock ? 'warn' : 'ok');
    qs('#edit-prompt').value = '';
    await refreshAssetsAndContext();
  } catch (err) { boxError('edit-error', err); }
}

async function createSet() {
  boxError('set-error', null);
  if (!state.productId) return;
  const ids = Array.from(state.selectedAssets);
  if (ids.length < 2) { boxError('set-error', { code: 'E_SET_MIN', message: '至少选 2 张 qa_passed 成品' }); return; }
  const rights = qs('#set-rights').value;
  if (!rights) { boxError('set-error', { code: 'E_SET_RIGHTS', message: '先确认成品版权 owned / licensed' }); return; }
  try {
    const set = await api('/set_create', { method: 'POST', body: { product_id: state.productId, asset_ids: ids, rights_status: rights, title: qs('#set-title').value.trim() || null } });
    toast(`图组 #${set.id} 已建（${set.status}）`, 'ok');
    state.selectedAssets.clear();
    await refreshAssetsAndContext();
  } catch (err) { boxError('set-error', err); }
}

async function exportGroup() {
  boxError('set-error', null);
  try {
    const sets = state.context?.sets || [];
    const latest = sets[0];
    const params = latest ? `?set_id=${latest.id}` : `?product_id=${state.productId}`;
    const data = await api(`/export_group${params}`);
    const links = (data.files || []).map(f => `<a class="p3-btn ghost small" href="${esc(f.url)}" target="_blank" rel="noopener" style="margin-right:6px;margin-top:6px">${esc(f.name)}</a>`).join('');
    qs('#export-result').innerHTML = `<div class="p3-note" style="margin-top:8px">导出 ${data.assets?.length || 0} 张；封面 #${esc(data.cover_asset_id)}；${esc(data.set_status || '')}<br>${links || '没有可下载文件'}</div>`;
    toast('图组清单与提示词书已生成', 'ok');
  } catch (err) { boxError('set-error', err); }
}

async function bindThread() {
  if (!state.productId || !state.account) return;
  try {
    await api('/studio/conversation_bind', { method: 'POST', body: {
      product_id: state.productId, account_handle: state.account,
      conversation_id: `studio-${state.productId}-${state.account}-${Date.now()}`,
    } });
    toast('风格线程已绑定/刷新', 'ok');
    await loadContext({ keepSelection: true });
  } catch (err) { globalError(err); }
}


async function loadHealth() {
  try {
    const resp = await fetch('/health', { cache: 'no-store' });
    const json = await resp.json();
    state.health = json.data || json;
    const mock = state.health.llm?.mock ?? true;
    qs('#mock-pill').textContent = mock ? '演示模式 · mock 不冒充成品' : '真实模型通道';
    qs('#mock-pill').className = `p3-pill ${mock ? 'warn' : 'ok'}`;
  } catch { /* health 不可用不阻断页面 */ }
}

function bindPage() {
  qs('#product-select').addEventListener('change', ev => {
    state.productId = Number(ev.target.value); state.selectedBases = []; state.selectedAssets.clear(); state.lastBatch = null;
    loadContext();
  });
  qs('#account-select').addEventListener('change', ev => { state.account = ev.target.value; loadContext({ keepSelection: true }); });
  qs('#reload-products').addEventListener('click', () => loadContext({ keepSelection: true }));
  qs('#tab-assets').addEventListener('click', () => { state.tab = 'assets'; renderBases(); });
  qs('#tab-refs').addEventListener('click', () => { state.tab = 'refs'; renderBases(); });
  qs('#btn-bind').addEventListener('click', bindThread);
  qs('#btn-batch').addEventListener('click', createBatch);
  qs('#reload-assets').addEventListener('click', refreshAssetsAndContext);
  qs('#btn-edit').addEventListener('click', submitEdit);
  qs('#btn-set').addEventListener('click', createSet);
  qs('#btn-export').addEventListener('click', exportGroup);
}

async function boot() {
  await loadHealth();
  const params = new URLSearchParams(location.search);
  state.productId = params.get('product_id') ? Number(params.get('product_id')) : null;
  state.account = params.get('account') || '';
  const refId = params.get('ref_item_id');
  await loadContext();
  if (refId) {
    const base = [...(state.context?.reference_bases || []), ...(state.context?.bases || [])].find(b => String(b.ref_item_id) === String(refId));
    if (base?.selectable) { state.selectedBases = [base.base_key]; renderBases(); updateBatchHint(); toast(`已带入参考样本 #${refId}；只拆结构`, 'warn'); }
    else toast(`参考样本 #${refId} 没有可用的本地图，或已用过`, 'warn');
  }
}

bindPage();
boot();
