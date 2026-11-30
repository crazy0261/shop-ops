import { api, renderTable, fmtTime, pill, toast, escapeHtml, jsonBlock, showError } from '/app.js';

const $ = (sel) => document.querySelector(sel);
const money = (value) => (value === null || value === undefined || value === '') ? '—' : `¥${Number(value).toFixed(2)}`;
const usd = (value) => (value === null || value === undefined || value === '') ? '—' : `$${Number(value).toFixed(2)}`;
const pct = (value) => (value === null || value === undefined || value === '') ? '—' : `${Number(value).toFixed(2)}%`;

function errToast(err) {
  toast(`${err.code || 'E_UNKNOWN'}｜${err.message || String(err)}${err.hint ? `｜${err.hint}` : ''}`, 'bad');
}

async function loadStatus() {
  const body = await api('/api/v1/m7/status');
  const data = body.data;
  $('#masthead-meta').textContent = `WORLDFIRST SANDBOX · ${data.counts.settlements} 结算 / ${data.counts.entries} 流水 / ${data.counts.cost_cards} 成本卡`;
  $('#kpi-mode').textContent = 'SANDBOX';
  const usdBalance = (data.balance.balances || []).find((item) => item.currency === 'USD');
  $('#kpi-balance').textContent = usdBalance ? usd(usdBalance.amount) : '—';
  $('#kpi-balance-note').textContent = data.balance.note;
  $('#kpi-quota').textContent = usd(data.available_quota.available_quota);
  const last = data.last_recon;
  if (last) {
    $('#kpi-recon').textContent = last.match_rate;
    $('#kpi-recon-note').textContent = `${last.matched}/${last.total} 匹配 · ${last.diff_count} 个差异`;
  } else {
    $('#kpi-recon').textContent = '未跑';
    $('#kpi-recon-note').textContent = '30 笔口径';
  }
  const wf = $('#wf-box');
  wf.innerHTML = `
    <div><strong>模式：</strong><span class="mono">${escapeHtml(data.mode)}</span>　<strong>Provider：</strong>${escapeHtml(data.account?.provider || '—')}</div>
    <div style="margin-top:6px"><strong>只读方法：</strong><span class="mono">${(data.readonly_methods || []).map(escapeHtml).join(' / ')}</span></div>
    <div style="margin-top:6px"><strong>禁止：</strong><span style="color:var(--danger)">${(data.forbidden || []).map(escapeHtml).join(' / ')}</span>（代码里没有这些方法）</div>
    <div style="margin-top:6px"><strong>下一步：</strong>${escapeHtml(data.next_step)}</div>
    <ul><li>余额与额度均为沙箱演示，不可用于真实提现或支付。</li><li>凭证不入库；资金账户只有 provider/currency 等非敏感字段。</li></ul>`;
}

async function loadPnl() {
  const period = $('#pnl-period').value;
  const anchor = $('#pnl-anchor').value || '';
  const body = await api(`/api/v1/m7/pnl?period=${encodeURIComponent(period)}${anchor ? `&anchor=${encodeURIComponent(anchor)}` : ''}`);
  const data = body.data;
  const feeAdRefund = Number(data.platform_fee_cny) + Number(data.ad_spend_cny) + Number(data.refund_cny);
  $('#pnl-kpis').innerHTML = `
    <div class="kpi-cell"><div class="k">收入（结算口径）</div><div class="v">${money(data.revenue.cny)}</div><div class="n">USD 毛额 ${usd(data.revenue.gross_usd)}</div></div>
    <div class="kpi-cell"><div class="k">落地成本</div><div class="v">${money(data.cost.cogs_cny)}</div><div class="n">${data.cost.orders} 单 · 批次成本可点开</div></div>
    <div class="kpi-cell"><div class="k">平台费 + 广告 + 退款</div><div class="v">${money(feeAdRefund.toFixed(2))}</div><div class="n">费 ${money(data.platform_fee_cny)} · 广 ${money(data.ad_spend_cny)} · 退 ${money(data.refund_cny)}</div></div>
    <div class="kpi-cell"><div class="k">利润 / 利润率</div><div class="v">${money(data.profit_cny)}</div><div class="n">${pct(data.margin_pct)}</div></div>`;
  $('#pnl-formula').textContent = `${data.from} → ${data.to} · ${data.formula}`;
  $('#gmv-max-note').innerHTML = `<span class="ttl">GMV Max 口径</span>${escapeHtml(data.gmv_max.label)}。${escapeHtml(data.gmv_max.note)}；归因比值 ${data.gmv_max.attributed_ratio ?? '—'}（仅参考）。`;

  const rows = [];
  for (const line of data.revenue.lines || []) {
    rows.push({ section: '收入', ref: line.statement_no, date: line.date, gross: line.gross, fee: line.fee,
      fx: line.fx_rate, cny: line.revenue_cny, batch: '', entry: line.source_entry_id, raw: line });
  }
  for (const line of data.cost.lines || []) {
    rows.push({ section: '成本', ref: line.batch_no, date: '', gross: line.landed_cost_cny, fee: '', fx: '',
      cny: line.cogs_cny, batch: line.batch_no, entry: line.cost_card_id, raw: line });
  }
  for (const line of data.ad_lines || []) {
    rows.push({ section: '广告', ref: `流水#${line.entry_id}`, date: line.date, gross: line.amount, fee: '', fx: '',
      cny: line.cny, batch: '', entry: line.entry_id, raw: line });
  }
  for (const line of data.refund_lines || []) {
    rows.push({ section: '退款', ref: `流水#${line.entry_id}`, date: line.date, gross: line.amount, fee: '', fx: '',
      cny: line.cny, batch: '', entry: line.entry_id, raw: line });
  }
  renderTable($('#pnl-lines'), [
    { header: '分区', key: 'section' },
    { header: '单据 / 批次', render: (r) => `<span class="mono">${escapeHtml(r.ref)}</span>` },
    { header: '日期', key: 'date' },
    { header: '原币', render: (r) => escapeHtml(r.gross) },
    { header: '平台费', render: (r) => escapeHtml(r.fee) },
    { header: '汇率', render: (r) => escapeHtml(r.fx) },
    { header: '人民币', render: (r) => `<span class="mono">${escapeHtml(r.cny)}</span>` },
    { header: '溯源', render: (r) => `<button class="btn ghost small" data-line="${escapeHtml(r.section)}|${escapeHtml(r.ref)}" type="button">原始行</button>` },
  ], rows, '这个区间还没有结算/成本行');
  for (const btn of document.querySelectorAll('[data-line]')) {
    btn.addEventListener('click', () => {
      const row = rows.find((item) => `${item.section}|${item.ref}` === btn.dataset.line);
      jsonBlock($('#pnl-detail'), row?.raw || {});
    });
  }
  const gaps = data.data_gaps || [];
  if (gaps.length) {
    const note = document.createElement('div');
    note.className = 'alert warn';
    note.innerHTML = `<span class="ttl">数据缺口（不估算）</span>${gaps.map((g) => escapeHtml(g.message || g.kind)).join('；')}`;
    $('#pnl-gaps').innerHTML = '';
    $('#pnl-gaps').appendChild(note);
  } else {
    $('#pnl-gaps').innerHTML = '';
  }
}

async function loadCosts() {
  const body = await api('/api/v1/m7/cost_cards');
  const rows = body.data || [];
  const products = [];
  for (const row of rows) {
    if (!products.some((item) => item.id === row.product_id)) products.push({ id: row.product_id, title: row.product_title });
  }
  $('#cost-product').innerHTML = products.map((item) => `<option value="${item.id}">#${item.id} ${escapeHtml(item.title)}</option>`).join('')
    || '<option value="">（先建沙箱演示账）</option>';
  renderTable($('#cost-table'), [
    { header: '商品', render: (r) => `${escapeHtml(r.product_title || '')}<div class="note">#${escapeHtml(r.product_id)}</div>` },
    { header: '批次', render: (r) => `<span class="mono">${escapeHtml(r.batch_no)}</span>` },
    { header: '生效', key: 'effective_date' },
    { header: '售价 USD', render: (r) => escapeHtml(r.list_price_usd) },
    { header: '落地成本', render: (r) => `<span class="mono">${money(r.landed_cost_cny)}</span>` },
    { header: '平台费率', render: (r) => escapeHtml(r.platform_fee_rate) },
    { header: '广告分摊', render: (r) => money(r.ad_alloc_cny) },
    { header: '退货损耗', render: (r) => escapeHtml(r.return_loss_rate) },
  ], rows, '还没有成本卡');
  $('#cost-meta').textContent = `${rows.length} 个批次`;
}

async function saveCost() {
  const payload = {
    product_id: Number($('#cost-product').value),
    batch_no: $('#cost-batch').value.trim(),
    effective_date: $('#cost-date').value,
    list_price_usd: $('#cost-price').value.trim(),
    unit_cost_cny: $('#cost-unit').value.trim(),
    first_leg_cny: $('#cost-first').value.trim() || '0',
    packaging_cny: $('#cost-pack').value.trim() || '0',
    platform_fee_rate: $('#cost-fee').value.trim() || '0',
    ad_alloc_cny: $('#cost-ad').value.trim() || '0',
    return_loss_rate: $('#cost-return').value.trim() || '0',
  };
  try {
    const body = await api('/api/v1/m7/cost_card_upsert', { method: 'POST', body: payload });
    toast(`成本卡 ${body.data.batch_no} 已保存，落地成本 ${money(body.data.landed_cost_cny)}`, 'ok');
    await loadCosts();
    await loadPnl();
  } catch (err) { errToast(err); }
}

function renderRecon(data) {
  const ok = data.passed ? 'ok' : 'bad';
  const kindLabel = { fee_diff: '手续费差', missing_in_ledger: '万里汇无入账', amount_mismatch: '金额不一致', date_mismatch: '日期差>1天' };
  $('#recon-summary').innerHTML = `
    <div class="alert ${ok}" style="margin-bottom:8px"><span class="ttl">匹配率 ${escapeHtml(data.match_rate)}（阈值 ${escapeHtml(data.threshold)}）</span>
    ${data.matched}/${data.total} 笔匹配；差异 ${data.difference_count} 条。口径：金额一致且日期差 ≤1 天；手续费差单独列。</div>`;
  $('#recon-meta').textContent = `${data.from} → ${data.to}`;
  renderTable($('#recon-diff'), [
    { header: '类型', render: (r) => pill(kindLabel[r.kind] || r.kind, r.kind === 'missing_in_ledger' ? 'bad' : 'warn') },
    { header: '结算单', render: (r) => `<span class="mono">${escapeHtml(r.statement_no)}</span>` },
    { header: '金额', render: (r) => escapeHtml(r.amount) },
    { header: '日期', key: 'date' },
    { header: '手续费差', render: (r) => escapeHtml(r.fee_diff ?? '—') },
    { header: '原因', key: 'reason' },
    { header: '怎么办', render: (r) => `<span style="color:var(--warn)">${escapeHtml(r.advice)}</span>` },
  ], data.differences || [], '没有差异');
  renderTable($('#recon-table'), [
    { header: '结算单', render: (r) => `<span class="mono">${escapeHtml(r.statement_no)}</span>` },
    { header: '结算日', key: 'settlement_date' },
    { header: '平台净额', render: (r) => escapeHtml(r.net) },
    { header: '入账单', render: (r) => escapeHtml(r.entry_id ?? '—') },
    { header: '入账金额', render: (r) => escapeHtml(r.entry_amount ?? '—') },
    { header: '入账日', render: (r) => escapeHtml(r.entry_date ?? '—') },
    { header: '结果', render: (r) => pill(r.match_label, r.match === 'matched' ? 'ok' : 'warn') },
  ], data.rows || [], '没有结算单');
}

async function loadRecon() {
  const body = await api('/api/v1/m7/reconciliation?days=30');
  renderRecon(body.data);
}

async function runRecon() {
  try {
    const body = await api('/api/v1/m7/reconciliation_run', { method: 'POST', body: { days: 30 } });
    renderRecon(body.data);
    await loadStatus();
  } catch (err) { errToast(err); }
}

async function loadEntries() {
  const body = await api('/api/v1/m7/entries?limit=120');
  renderTable($('#entries-table'), [
    { header: 'ID', render: (r) => `<span class="mono">#${escapeHtml(r.id)}</span>` },
    { header: '方向', render: (r) => pill(r.direction === 'in' ? '入' : '出', r.direction === 'in' ? 'ok' : 'warn') },
    { header: '金额', render: (r) => `${escapeHtml(r.amount)} ${escapeHtml(r.currency)}` },
    { header: '汇率', render: (r) => escapeHtml(r.fx_rate || '—') },
    { header: '手续费', render: (r) => escapeHtml(r.fee ?? '—') },
    { header: '类型', key: 'ref_type' },
    { header: '关联单号', render: (r) => `<span class="mono">${escapeHtml(r.ref_id || '')}</span>` },
    { header: '发生时间', render: (r) => escapeHtml(fmtTime(r.occurred_at)) },
  ], body.data || [], '还没有资金流水');
  $('#entries-meta').textContent = `${body.data.length} 行`;
}

async function loadFx() {
  const body = await api('/api/v1/m7/fx_rates');
  renderTable($('#fx-table'), [
    { header: '币种', key: 'currency' },
    { header: '日期', key: 'rate_date' },
    { header: '→ CNY', render: (r) => `<span class="mono">${escapeHtml(r.rate_to_cny)}</span>` },
    { header: '来源', key: 'source' },
    { header: '测试', render: (r) => pill(r.is_test ? 'is_test=1' : '真实', r.is_test ? 'ok' : 'bad') },
  ], body.data || [], '还没有汇率；先建沙箱演示账或手工补录');
}

async function saveFx() {
  const payload = { currency: 'USD', rate_date: $('#fx-date').value, rate_to_cny: $('#fx-rate').value.trim() };
  try {
    const body = await api('/api/v1/m7/fx_rate_upsert', { method: 'POST', body: payload });
    toast(`汇率 ${body.data.rate_date} 已保存：${body.data.rate_to_cny}`, 'ok');
    await loadFx();
    await loadPnl();
  } catch (err) { errToast(err); }
}

async function exportCsv(kind) {
  try {
    const body = await api(`/api/v1/m7/export?kind=${kind}`);
    toast(`已导出 ${body.data.rows} 行：${body.data.name}`, 'ok');
    window.location.href = body.data.url;
  } catch (err) { errToast(err); }
}

$('#pnl-refresh').addEventListener('click', () => loadPnl().catch(errToast));
$('#pnl-export').addEventListener('click', () => exportCsv('pnl'));
$('#cost-save').addEventListener('click', saveCost);
$('#recon-run').addEventListener('click', runRecon);
$('#recon-export').addEventListener('click', () => exportCsv('recon'));
$('#fx-save').addEventListener('click', saveFx);

(async () => {
  const d = new Date();
  $('#pnl-anchor').value = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  $('#cost-date').value = $('#pnl-anchor').value;
  $('#fx-date').value = $('#pnl-anchor').value;
  try {
    await loadStatus();
    await loadCosts();
    await loadPnl();
    await loadRecon();
    await loadEntries();
    await loadFx();
  } catch (err) {
    showError($('#pnl-lines'), err, '资金台账加载失败');
  }
})();