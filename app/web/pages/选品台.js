import { api, fmtTime, toast, showError, escapeHtml } from '/app.js';

const $ = (sel) => document.querySelector(sel);
const state = { ws: new URLSearchParams(location.search).get('ws') || 'g2demo', run: null, card: null,
  focusProduct: new URLSearchParams(location.search).get('product_id') };

const DECISION = {
  worth: { label: '值得做', cls: 'ok' },
  watch: { label: '观察', cls: 'warn' },
  pass: { label: '不做', cls: 'bad' },
};

const money = (value) => (value === null || value === undefined || value === '' ? '—' : `$${value}`);
const num = (value, suffix = '') => (value === null || value === undefined || value === '' ? '—' : `${value}${suffix}`);
const wq = () => `workspace_id=${encodeURIComponent(state.ws)}`;

function pill(text, kind = '') {
  return `<span class="pill ${kind}">${escapeHtml(text)}</span>`;
}

function decisionPill(code, label) {
  return `<span class="pill ${DECISION[code]?.cls || ''}">${escapeHtml(label || DECISION[code]?.label || code)}</span>`;
}

function sourceBadge(source) {
  const raw = String(source || '未标');
  let text = raw;
  if (raw.startsWith('rates:')) text = `费率 ${raw.slice(6)}`;
  else if (raw.includes('category_map')) text = '类目表 + 市场价';
  else if (raw.includes('market_price') && raw.includes('default')) text = '市场价 + 默认';
  else if (raw.includes('demo')) text = '演示';
  const kind = raw.includes('demo') ? 'demo' : (raw.startsWith('rates:') ? 'rate' : '');
  return `<span class="src-badge ${kind}" title="${escapeHtml(raw)}">${escapeHtml(text)}</span>`;
}

function costStatus(status) {
  return { ok: '来源齐', default: '默认费率', missing: '待补' }[status] || status || '—';
}

function setNotice(overview) {
  const cov = overview.coverage || {};
  const latest = overview.latest_run;
  const demo = overview.products_demo || 0;
  const real = overview.products_real || 0;
  const el = $('#notice');
  if (state.ws === 'demo') {
    el.innerHTML = `<strong>demo：G1 的 ${overview.products_total} 条演示货盘</strong>（is_test：${demo}）。` +
      `有市场价 ${cov.with_market_price || 0} 条；缺市场价的卡片最高只能判 watch，不构成真实选品结论。` +
      ` 完整六项成本与供应商评分示例在 <a href="?ws=g2demo">g2demo</a>。`;
    return;
  }
  el.innerHTML = `<strong>g2demo：${overview.products_total} 条演示商品</strong>（真实 ${real} / 演示 ${demo}）。` +
    ` 成本、市场价与供应商数据均为流程夹具，不是真实市场调研；判定规则照样执行：缺采购价不出分、缺市场价最高 watch。` +
    (latest ? ` 最近批次 #${latest.id}，引擎 ${escapeHtml(latest.engine_version || '—')}。` : ' 还没有评分批次，点右上生成排名。');
}

function renderKpis(overview) {
  const run = state.run;
  $('#k-products').textContent = overview.products_total ?? '—';
  $('#k-products-note').textContent = `真实 ${overview.products_real ?? 0} · 演示 ${overview.products_demo ?? 0}`;
  $('#k-scored').textContent = run?.product_count ?? 0;
  $('#k-scored-note').textContent = run ? `批次 #${run.run_id} · 缺采购价 ${run.missing_cost_count ?? 0}` : '还没有评分';
  $('#k-worth').textContent = run?.counts?.worth ?? '—';
  $('#k-watch').textContent = run?.counts?.watch ?? '—';
  $('#k-pass').textContent = run?.counts?.pass ?? '—';

  $('#run-main').textContent = run
    ? `#${run.run_id} · ${run.product_count} 条 · ${fmtTime(run.created_at)}`
    : '尚未评分';
  $('#run-hash').textContent = run ? `指纹 ${String(run.inputs_hash || '').slice(0, 16)}` : '—';
  $('#run-stamp').textContent = run ? `${run.engine_version || '—'} · ${run.supplier_avg ? `供应商均分 ${run.supplier_avg}` : ''} · ${run.demo_count ?? 0} 条演示` : '—';
}

function filteredRows() {
  const rows = state.run?.ranking || [];
  const decision = $('#f-decision').value;
  const q = ($('#f-q').value || '').trim().toLowerCase();
  const score = $('#f-score').value;
  const gapOnly = $('#f-gap').checked;
  return rows.filter((row) => {
    if (decision && row.decision !== decision) return false;
    if (score && (row.total ?? 0) < Number(score)) return false;
    if (gapOnly && !row.blocked_reason) return false;
    if (!q) return true;
    return `${row.product_id} ${row.title} ${row.category_id || ''}`.toLowerCase().includes(q);
  });
}

function renderRanking() {
  const all = state.run?.ranking || [];
  const rows = filteredRows();
  const host = $('#ranking');
  if (!all.length) {
    host.innerHTML = '<div class="g2-empty">还没有评分批次。点右上「重新生成排名」，或在商品档案补齐货盘后再跑。</div>';
    $('#list-hint').textContent = '0 条';
    return;
  }
  const head = `<table class="grid g2-rank-table">
    <thead><tr>
      <th class="c-rank">#</th>
      <th>商品</th>
      <th>供应商（独立）</th>
      <th class="num">毛利率</th>
      <th class="num">保本 / 市场</th>
      <th class="num">总分</th>
      <th>判定</th>
      <th class="c-op"></th>
    </tr></thead><tbody>`;
  const body = rows.map((row) => {
    const gate = row.hard_gate ? `<span class="mini-bad">硬门槛 ${escapeHtml(row.hard_gate)}</span>` : '';
    const blocked = row.blocked_reason ? `<div class="g2-blocked">${escapeHtml(row.blocked_reason)}</div>` : '';
    const score = row.total === null ? '<span class="g2-dim">不出分</span>' : `<b>${escapeHtml(String(row.total))}</b>`;
    return `<tr data-product="${row.product_id}" class="rank-row">
      <td class="c-rank"><span class="g2-rank">${row.rank}</span></td>
      <td>
        <span class="g2-line2">${escapeHtml(row.title || '—')}</span>
        <span class="note">#${row.product_id} · ${escapeHtml(row.category_id || '未分类')}${row.is_test ? ' · 演示' : ''}</span>
        ${blocked}${gate}
      </td>
      <td class="supplier-cell">
        <span class="g2-num">${row.supplier_total ?? '—'}</span>
        <span class="note">${escapeHtml(row.supplier_grade_label || row.supplier_grade || '—')} · 不并入总分</span>
      </td>
      <td class="num">${num(row.margin_pct, '%')}</td>
      <td class="num">${money(row.break_even_price)}<span class="g2-slash">/</span>${money(row.market_price)}</td>
      <td class="num">${score}</td>
      <td>${decisionPill(row.decision, row.decision_label)}</td>
      <td class="c-op"><button class="btn ghost small" data-open="${row.product_id}" type="button">选品卡</button></td>
    </tr>`;
  }).join('');
  host.innerHTML = head + body + '</tbody></table>';
  $('#list-hint').textContent = `显示 ${rows.length} / ${all.length} 条`;
  host.querySelectorAll('.rank-row').forEach((tr) => {
    tr.addEventListener('click', (ev) => {
      if (ev.target.closest('button')) return;
      openCard(Number(tr.dataset.product));
    });
  });
  host.querySelectorAll('[data-open]').forEach((btn) => {
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      openCard(Number(btn.dataset.open));
    });
  });
}

function dimensionRows(dimensions) {
  return (dimensions || []).map((dim) => {
    const score = dim.score === null || dim.score === undefined ? null : Number(dim.score);
    const cls = score === null ? '' : (score >= 70 ? 'ok' : (score >= 55 ? '' : 'bad'));
    return `<div class="g2-dim">
      <div class="g2-dim-head">
        <span>${escapeHtml(dim.label)} <em>${dim.weight}%</em></span>
        <span class="g2-num">${score ?? '—'}</span>
      </div>
      <div class="g2-bar"><i class="${cls}" style="width:${score === null ? 0 : Math.max(0, Math.min(100, score))}%"></i></div>
    </div>`;
  }).join('');
}

function costTable(cost) {
  const items = cost?.items || [];
  return `<table class="g2-cost-table">
    <thead><tr><th>成本项</th><th class="num">金额</th><th>来源</th><th>状态</th></tr></thead>
    <tbody>${items.map((item) => `<tr>
      <td><b>${escapeHtml(item.label)}</b><div class="note mono">${escapeHtml(item.key)}</div></td>
      <td class="num">${money(item.amount)}</td>
      <td>${sourceBadge(item.source)}${item.estimated ? '<span class="est">est</span>' : ''}</td>
      <td><span class="cost-status ${item.status || ''}">${costStatus(item.status)}</span><div class="note">${escapeHtml(item.formula || '')}</div></td>
    </tr>`).join('')}</tbody>
  </table>`;
}

function supplierTable(supplier) {
  if (!supplier) return '<p class="g2-empty">没有供应商数据。</p>';
  const flags = (supplier.flags || []).map((f) => `<span class="est">${escapeHtml(f)}</span>`).join(' ');
  return `<div class="g2-supplier-head">
      <div><span class="g2-supplier-score">${supplier.total ?? '—'}</span><span class="note"> / 100</span></div>
      <div>${pill(supplier.grade_label || supplier.grade || '—', supplier.grade === 'stable' ? 'ok' : (supplier.grade === 'avoid' ? 'bad' : 'warn'))}${flags}</div>
    </div>
    <table class="g2-supplier-table">
      <thead><tr><th>五项</th><th class="num">值</th><th class="num">得分</th><th class="num">权重</th></tr></thead>
      <tbody>${(supplier.items || []).map((item) => `<tr>
        <td>${escapeHtml(item.label)}${item.unknown ? '<span class="est">unknown=50</span>' : ''}<div class="note mono">${escapeHtml(item.source || '')}</div></td>
        <td class="num">${escapeHtml(String(item.value ?? '—'))}</td>
        <td class="num">${item.score ?? '—'}</td>
        <td class="num">${item.weight}%</td>
      </tr>`).join('')}</tbody>
    </table>
    <p class="g2-separate-note">独立参考分：只用于挑供应商，不参与 45/30/25 选品总分。</p>
    ${supplier.note ? `<p class="note">${escapeHtml(supplier.note)}</p>` : ''}`;
}

function marketSection(card) {
  const labels = card.market_keys || {};
  const values = card.market_inputs || {};
  const sources = card.market_input_sources || {};
  const rows = Object.entries(labels).filter(([key]) => key !== 'note').map(([key, label]) => {
    const value = values[key];
    return `<div class="g2-kv"><span>${escapeHtml(label)}</span><b>${escapeHtml(String(value ?? '—'))}</b>${sources[key] ? `<span class="note">${escapeHtml(String(sources[key]))}</span>` : ''}</div>`;
  }).join('');
  return `<div class="g2-market">${rows || '<span class="note">未录入市场数据</span>'}</div>`;
}

function dataQuality(card) {
  const q = card.data_quality || {};
  const chips = [
    ...(q.missing || []).map((x) => `<span class="q bad">缺 ${escapeHtml(x)}</span>`),
    ...(q.defaults || []).map((x) => `<span class="q warn">默认 ${escapeHtml(x)}</span>`),
    ...(q.demo_inputs || []).map((x) => `<span class="q demo">演示 ${escapeHtml(x)}</span>`),
  ].join('');
  return chips || '<span class="q">数据齐</span>';
}

function renderCard(card) {
  const body = $('#card-body');
  const summary = card.cost?.summary || {};
  const quality = dataQuality(card);
  const gate = card.hard_gate ? `<span class="mini-bad">硬门槛：${escapeHtml(card.hard_gate)}</span>` : '';
  const blocked = card.blocked_reason ? `<div class="g2-blocked big">${escapeHtml(card.blocked_reason)}</div>` : '';
  const reason = card.reason ? `<div class="g2-reason ${DECISION[card.decision]?.cls || ''}">${escapeHtml(card.reason)}</div>` : '';
  body.innerHTML = `
    <div class="g2-card-top">
      <div>
        <div class="g2-card-overline">PRODUCT #${card.product_id} ${card.is_test ? '· 演示商品' : ''}</div>
        <h3>${escapeHtml(card.product?.title || '—')}</h3>
        <p class="g2-meta">${escapeHtml(card.product?.category_id || '未分类')} · 引擎 ${escapeHtml(card.engine_version || '—')} · ${escapeHtml(card.inputs_hash?.slice(0, 12) || '')}</p>
      </div>
      <div class="g2-total">
        <strong>${card.total === null || card.total === undefined ? '—' : card.total}</strong>
        <span>总分 / 100</span>
        ${decisionPill(card.decision, card.decision_label)}
      </div>
    </div>
    ${reason}${blocked}${gate ? `<p>${gate}</p>` : ''}
    <div class="g2-section">
      <div class="g2-section-head"><h4>六项成本</h4><span>${money(summary.landed_cost)} 落地</span></div>
      ${costTable(card.cost)}
      <div class="g2-summary">
        <div><span>保本价</span><b>${money(summary.break_even_price)}</b></div>
        <div><span>市场价</span><b>${money(summary.market_price)}</b></div>
        <div><span>单件毛利</span><b>${money(summary.margin_amount)}</b></div>
        <div><span>毛利率</span><b>${num(summary.margin_pct, '%')}</b></div>
        <div><span>安全垫</span><b>${num(summary.safety_cushion, '×')}</b></div>
        <div><span>计费重</span><b>${num(summary.chargeable_kg, ' kg')}</b></div>
      </div>
      <div class="g2-quality">${quality}</div>
    </div>
    <div class="g2-section">
      <div class="g2-section-head"><h4>三维分数</h4><span>45 / 30 / 25</span></div>
      <div class="g2-dims">${dimensionRows(card.dimensions)}</div>
    </div>
    <div class="g2-section g2-supplier-section">
      <div class="g2-section-head"><h4>供应商五项</h4><span class="g2-separate-tag">独立栏 · 不并入总分</span></div>
      ${supplierTable(card.supplier)}
    </div>
    <div class="g2-section">
      <div class="g2-section-head"><h4>市场输入</h4><span>人工/演示可追</span></div>
      ${marketSection(card)}
    </div>
    <div class="g2-card-actions">
      <a class="btn ghost" href="/pages/上架台.html?ws=${encodeURIComponent(state.ws)}&product_id=${card.product_id}">去上架台</a>
      <span class="note">${escapeHtml(card.disclaimer || '演示数据，不构成真实选品结论')}</span>
    </div>`;
}

async function openCard(productId) {
  document.querySelectorAll('.rank-row.active').forEach((tr) => tr.classList.remove('active'));
  const row = document.querySelector(`.rank-row[data-product="${productId}"]`);
  if (row) row.classList.add('active');
  $('#card-hint').textContent = `商品 #${productId}`;
  try {
    const res = await api(`/api/v1/m3/selection_card?${wq()}&product_id=${productId}`);
    state.card = res.data;
    renderCard(res.data);
  } catch (err) {
    showError($('#card-body'), err, '读取选品卡失败');
  }
}

async function loadWorkspace() {
  try {
    const overview = await api(`/api/v1/m3/selection_overview?${wq()}`);
    setNotice(overview.data);
    if (overview.data.latest_run?.id) {
      const run = await api(`/api/v1/m3/selection_run?${wq()}&run_id=${overview.data.latest_run.id}`);
      const summary = run.data.summary || {};
      state.run = {
        run_id: run.data.id,
        inputs_hash: run.data.inputs_hash,
        engine_version: run.data.engine_version,
        created_at: run.data.created_at,
        ...summary,
      };
      renderKpis(overview.data);
      renderRanking();
    } else {
      state.run = null;
      renderKpis(overview.data);
      renderRanking();
    }
  } catch (err) {
    showError($('#ranking'), err, '读取选品台失败');
  }
}

async function batch(silent = false) {
  const btn = $('#btn-batch');
  btn.disabled = true;
  try {
    const res = await api(`/api/v1/m3/selection_batch?${wq()}`, { method: 'POST', body: { actor: 'ui' } });
    const data = res.data;
    state.run = { ...data, ranking: data.ranking };
    renderKpis(await api(`/api/v1/m3/selection_overview?${wq()}`).then((r) => r.data));
    renderRanking();
    if (!silent) {
      toast(`批次 #${data.run_id}：值得做 ${data.counts.worth} / 观察 ${data.counts.watch} / 不做 ${data.counts.pass}`, 'ok');
    }
  } catch (err) {
    showError($('#ranking'), err, '生成排名失败');
  } finally {
    btn.disabled = false;
  }
}

function bind() {
  $('#ws').value = state.ws;
  $('#ws').addEventListener('change', async () => {
    state.ws = $('#ws').value;
    state.run = null;
    state.card = null;
    $('#card-body').innerHTML = '<p class="g2-empty">点任一行查看六项成本、三维分数、供应商五项与数据缺口。</p>';
    history.replaceState(null, '', `?ws=${state.ws}`);
    await loadWorkspace();
  });
  ['#f-decision', '#f-score'].forEach((sel) => $(sel).addEventListener('change', renderRanking));
  $('#f-q').addEventListener('input', renderRanking);
  $('#f-gap').addEventListener('change', renderRanking);
  $('#btn-reset').addEventListener('click', () => {
    $('#f-decision').value = '';
    $('#f-score').value = '';
    $('#f-q').value = '';
    $('#f-gap').checked = false;
    renderRanking();
  });
  $('#btn-batch').addEventListener('click', () => batch(false));
  $('#btn-export').addEventListener('click', async () => {
    try {
      if (!state.run) await batch(true);
      const res = await api(`/api/v1/m3/selection_export?${wq()}&run_id=${state.run.run_id}`);
      toast(`已导出 ${res.data.rows} 行`, 'ok');
      window.location.href = res.data.url;
    } catch (err) {
      toast(`${err.code || ''} ${err.message || err}`, 'bad');
    }
  });
}

bind();
loadWorkspace().then(() => {
  if (state.focusProduct && state.run) openCard(Number(state.focusProduct));
});
