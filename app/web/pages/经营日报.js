import { api, renderTable, fmtTime, pill, toast, escapeHtml, jsonBlock, showError } from '/app.js';

const $ = (sel) => document.querySelector(sel);
const money = (value) => (value === null || value === undefined || value === '') ? '—' : `¥${Number(value).toFixed(2)}`;
const num = (value) => (value === null || value === undefined || value === '') ? '—' : Number(value).toLocaleString();
const pct = (value) => (value === null || value === undefined || value === '') ? '无基线' : `${Number(value).toFixed(2)}%`;
const deltaClass = (value) => Number(value) < 0 ? 'delta down' : 'delta up';

let currentReport = null;
let currentDate = '';

function errToast(err) {
  toast(`${err.code || 'E_UNKNOWN'}｜${err.message || String(err)}${err.hint ? `｜${err.hint}` : ''}`, 'bad');
}
function pad(n) { return String(n).padStart(2, '0'); }
function isoDate(d) { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; }
function daysAgo(n) { const d = new Date(); d.setDate(d.getDate() - n); return isoDate(d); }

async function loadStatus() {
  const body = await api('/api/v1/m8/status');
  const data = body.data;
  $('#masthead-meta').textContent = `SANDBOX · ${data.counts.reports} 份日报 / ${data.counts.data_gaps} 个缺口 · 每日 ${data.daily_at}`;
  const report = data.last_report;
  $('#report-meta').textContent = report ? `最近生成 ${fmtTime(report.generated_at)}${report.no_data ? ' · 当天无数据' : ''}` : '还没有日报';
}

async function loadReport(date) {
  const body = await api(`/api/v1/m8/daily_report?date=${encodeURIComponent(date)}`);
  const data = body.data;
  currentReport = data;
  currentDate = date;
  $('#report-date').value = date;
  $('#report-headline').textContent = data.headline + (data.no_data ? '（no_data，不估算）' : '');
  const kpis = data.kpis || {};
  const compare = data.compare || {};
  const deltas = compare.delta_pct || {};
  $('#report-kpis').innerHTML = `
    <div class="kpi-cell"><div class="k">GMV</div><div class="v">${money(kpis.gmv)}</div><div class="n ${deltaClass(deltas.gmv)}">环比 ${pct(deltas.gmv)}</div></div>
    <div class="kpi-cell"><div class="k">订单</div><div class="v">${num(kpis.orders)}</div><div class="n ${deltaClass(deltas.orders)}">环比 ${pct(deltas.orders)}</div></div>
    <div class="kpi-cell"><div class="k">曝光</div><div class="v">${num(kpis.views)}</div><div class="n ${deltaClass(deltas.views)}">环比 ${pct(deltas.views)}${kpis.views_complete === false ? ' · 有缺失' : ''}</div></div>
    <div class="kpi-cell"><div class="k">广告花费</div><div class="v">${money(kpis.ad_spend)}</div><div class="n">归因 GMV ${money(kpis.ad_gmv)}（含自然单）</div></div>
    <div class="kpi-cell"><div class="k">退款</div><div class="v">${money(kpis.refunds)}</div><div class="n">退款率（高才提示）</div></div>`;

  const rows = [];
  for (const name of ['gmv', 'orders', 'views', 'ad_spend', 'refunds']) {
    rows.push({ metric: name, current: kpis[name], baseline: compare[`${name}_avg`], delta: deltas[name] });
  }
  renderTable($('#report-compare'), [
    { header: '指标', key: 'metric' },
    { header: 'T-1', render: (r) => escapeHtml(r.current ?? '缺失') },
    { header: '前 7 日均值', render: (r) => escapeHtml(r.baseline ?? '无基线') },
    { header: '变化', render: (r) => `<span class="${deltaClass(r.delta)}">${pct(r.delta)}</span>` },
    { header: '基线天数', render: () => escapeHtml(compare.baseline_days ?? '—') },
  ], rows, '没有对比数据');

  const gmvMax = data.gmv_max || {};
  $('#gmv-max-note').innerHTML = `<span class="ttl">GMV Max 口径</span>${escapeHtml(gmvMax.label)}。${escapeHtml(gmvMax.note)}；归因比值 ${escapeHtml(gmvMax.attributed_ratio ?? '—')}，不计入收入。`;

  $('#kpi-gmv').textContent = money(kpis.gmv);
  $('#kpi-gmv-note').innerHTML = `<span class="${deltaClass(deltas.gmv)}">环比 ${pct(deltas.gmv)}</span>`;
  $('#kpi-orders').textContent = num(kpis.orders);
  $('#kpi-orders-note').innerHTML = `<span class="${deltaClass(deltas.orders)}">环比 ${pct(deltas.orders)}</span>`;
  $('#kpi-views').textContent = num(kpis.views);
  $('#kpi-views-note').innerHTML = `<span class="${deltaClass(deltas.views)}">环比 ${pct(deltas.views)}</span>${kpis.views_complete === false ? ' · 有缺失' : ''}`;
  $('#kpi-ad').textContent = money(kpis.ad_spend);
  $('#kpi-ad-note').textContent = `归因 GMV ${money(kpis.ad_gmv)}，含自然单`;

  const bestRows = (data.best_sellers || []).map((item) => ({ ...item, gmv_max: '不含 ad_gmv' }));
  renderTable($('#best-table'), [
    { header: '商品', render: (r) => `${escapeHtml(r.title || '')}<div class="note">#${escapeHtml(r.product_id)}</div>` },
    { header: 'GMV', render: (r) => money(r.gmv) },
    { header: '订单', render: (r) => num(r.orders) },
    { header: '原始行', render: (r) => `<span class="mono">#${escapeHtml(r.metric_row_id)}</span>` },
  ], bestRows, '没有可展示的商品');

  const gaps = data.data_gaps || [];
  $('#gaps-box').innerHTML = gaps.length
    ? `<div class="alert warn" style="margin:0"><span class="ttl">数据缺口 ${gaps.length} 条（不估算）</span>${gaps.map((g) => `<div>· ${escapeHtml(g.kind)}：${escapeHtml(g.reason || '')}</div>`).join('')}</div>`
    : '<div class="alert ok" style="margin:0"><span class="ttl">没有数据缺口</span>所有 T-1 指标都有源数据行。</div>';
  await loadDiagnostics(date);
  await loadMetrics();
}

async function loadDiagnostics(date) {
  const body = await api(`/api/v1/m8/diagnostics?date=${encodeURIComponent(date)}`);
  const diagnostics = body.data.diagnostics || [];
  renderTable($('#diagnostics-table'), [
    { header: '级别', render: (r) => pill(r.severity_label, r.severity === 'high' ? 'bad' : (r.severity === 'low' ? 'ok' : 'warn')) },
    { header: '诊断', render: (r) => `${escapeHtml(r.title)}<div class="note">${escapeHtml(r.code)}</div>` },
    { header: '说明', key: 'message' },
    { header: '指标依据', render: (r) => {
      const b = r.metric_basis || {};
      return `<span class="mono">${escapeHtml(b.metric || '')}</span> 当前 ${escapeHtml(b.current ?? '—')} / 基线 ${escapeHtml(b.baseline ?? '—')} / 变化 ${escapeHtml(b.delta_pct ?? '—')}`;
    } },
    { header: '源数据', render: (r) => `<span class="mono">${(r.metric_basis?.source_row_ids || []).join(', ') || '—'}</span>` },
    { header: '操作', render: (r) => `<button class="btn ghost small" data-trace="${escapeHtml(r.id)}" type="button">看源数据</button>` },
  ], diagnostics, 'T-1 没有诊断（或当天无数据）');
  for (const btn of document.querySelectorAll('[data-trace]')) {
    btn.addEventListener('click', () => traceDiagnostic(date, btn.dataset.trace));
  }

  const top3 = body.data.today_top3 || [];
  renderTable($('#top3-table'), [
    { header: '#', key: 'rank' },
    { header: '动作', render: (r) => `<strong>${escapeHtml(r.action)}</strong><div class="note">${escapeHtml(r.expected_effect || '')}</div>` },
    { header: '责任', key: 'owner' },
    { header: '为什么', key: 'why' },
    { header: '指标依据', render: (r) => {
      const b = r.metric_basis || {};
      return `<span class="mono">${escapeHtml(b.metric || '')}</span> ${escapeHtml(b.current ?? '—')} vs ${escapeHtml(b.baseline ?? '—')}（${escapeHtml(b.delta_pct ?? '—')}）`;
    } },
    { header: '溯源', render: (r) => r.anomaly_id
      ? `<button class="btn ghost small" data-trace="${escapeHtml(r.anomaly_id)}" type="button">看源数据</button>`
      : '<span class="note">常规动作</span>' },
  ], top3, '没有今日动作');
  for (const btn of document.querySelectorAll('#top3-table [data-trace]')) {
    btn.addEventListener('click', () => traceDiagnostic(date, btn.dataset.trace));
  }
}

async function traceDiagnostic(date, id) {
  try {
    const body = await api(`/api/v1/m8/diagnostic_trace?date=${encodeURIComponent(date)}&id=${encodeURIComponent(id)}`);
    const data = body.data;
    const rows = (data.rows || []).map((row) => ({
      ...row, role_label: row.role === 'current' ? '当前 T-1' : '基线',
    }));
    $('#trace-box').innerHTML = `<div class="alert ok" style="margin-bottom:8px"><span class="ttl">${escapeHtml(data.diagnostic.title)}</span>${escapeHtml(data.trace_note)}</div><div id="trace-table"></div>`;
    renderTable($('#trace-table'), [
      { header: '角色', render: (r) => pill(r.role_label, r.role === 'current' ? 'bad' : '') },
      { header: '日期', key: 'date' },
      { header: '商品', render: (r) => `${escapeHtml(r.product_title || '')}<div class="note">#${escapeHtml(r.product_id)}</div>` },
      { header: '曝光', render: (r) => escapeHtml(r.views ?? '缺失') },
      { header: '订单', render: (r) => num(r.orders) },
      { header: 'GMV', render: (r) => money(r.gmv) },
      { header: '广告花费', render: (r) => money(r.ad_spend) },
      { header: '归因 GMV', render: (r) => `${money(r.ad_gmv)}<div class="note">含自然单</div>` },
      { header: '源行', render: (r) => `<span class="mono">#${escapeHtml(r.id)}</span>` },
    ], rows, '没有源数据行');
    jsonBlock($('#trace-json'), { metric_basis: data.metric_basis });
  } catch (err) { errToast(err); }
}

async function loadMetrics() {
  const body = await api(`/api/v1/m8/metrics?date_from=${daysAgo(7)}&date_to=${daysAgo(1)}`);
  const rows = body.data || [];
  renderTable($('#metrics-table'), [
    { header: '日期', key: 'date' },
    { header: '商品', render: (r) => `${escapeHtml(r.product_title || '')}<div class="note">${escapeHtml(r.source_ref || '')}</div>` },
    { header: '曝光', render: (r) => r.views === null ? pill('缺失', 'warn') : num(r.views) },
    { header: '订单', render: (r) => num(r.orders) },
    { header: 'GMV', render: (r) => money(r.gmv) },
    { header: '广告花费', render: (r) => money(r.ad_spend) },
    { header: '归因 GMV', render: (r) => `${money(r.ad_gmv)}<div class="note">含自然单</div>` },
    { header: '退款', render: (r) => money(r.refunds) },
    { header: '来源', render: (r) => `<span class="mono">${escapeHtml(r.source)}</span><div class="note">${escapeHtml(fmtTime(r.fetched_at))}</div>` },
  ], rows, '最近 7 天没有指标；先点“建 7 天沙箱指标”');
}

async function refreshAll() {
  await loadStatus();
  await loadReport($('#report-date').value || daysAgo(1));
}

async function generateReport() {
  const date = $('#report-date').value || daysAgo(1);
  try {
    const body = await api('/api/v1/m8/report_generate', { method: 'POST', body: { date } });
    toast(`${date} 日报已重算${body.data.no_data ? '（无数据，未估算）' : ''}`, body.data.no_data ? 'bad' : 'ok');
    await refreshAll();
  } catch (err) { errToast(err); }
}

async function seedDemo() {
  try {
    const body = await api('/api/v1/m8/seed_demo', { method: 'POST', body: {} });
    toast(`已建 ${body.data.metrics_rows} 行指标 × 7 天，并回填 3 天日报`, 'ok');
    await refreshAll();
  } catch (err) { errToast(err); }
}

async function metricsSync() {
  try {
    const body = await api('/api/v1/m8/metrics_sync', { method: 'POST', body: {} });
    toast(`T-1 回流：${body.data.rows} 行 · ${body.data.status}`, body.data.status === 'ok' ? 'ok' : 'bad');
    await refreshAll();
  } catch (err) { errToast(err); }
}

async function exportCsv(kind) {
  try {
    const query = kind === 'report' ? `&date=${encodeURIComponent($('#report-date').value || daysAgo(1))}` : '';
    const body = await api(`/api/v1/m8/export?kind=${kind}${query}`);
    toast(`已导出 ${body.data.rows} 行：${body.data.name}`, 'ok');
    window.location.href = body.data.url;
  } catch (err) { errToast(err); }
}

$('#report-load').addEventListener('click', () => loadReport($('#report-date').value).catch(errToast));
$('#report-generate').addEventListener('click', generateReport);
$('#report-export').addEventListener('click', () => exportCsv('report'));
$('#metrics-export').addEventListener('click', () => exportCsv('metrics'));
$('#seed-demo').addEventListener('click', seedDemo);
$('#metrics-sync').addEventListener('click', metricsSync);

(async () => {
  const qdate = new URLSearchParams(window.location.search).get('date');
  $('#report-date').value = qdate || daysAgo(1);
  try {
    await refreshAll();
  } catch (err) {
    showError($('#report-kpis'), err, '经营日报加载失败');
  }
})();