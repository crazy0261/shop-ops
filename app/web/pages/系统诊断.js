import { api, renderTable, fmtTime, pill, showError, exportCsv, escapeHtml, shortJson } from '/app.js';

const $ = (sel) => document.querySelector(sel);
let filterType = '';

function renderConfig(cfg) {
  const rows = [
    { k: 'version', v: cfg.version },
    { k: 'host / port', v: `${cfg.host}:${cfg.port}` },
    { k: 'default_workspace', v: cfg.default_workspace },
    { k: 'db_path', v: cfg.db_path },
    { k: 'export_dir', v: cfg.export_dir },
    { k: 'llm_mode', v: cfg.llm_mode },
    { k: 'llm_key', v: cfg.llm_key },
    { k: 'llm_base_url', v: cfg.llm_base_url },
    { k: 'llm_models', v: Object.entries(cfg.llm_models || {}).map(([c, m]) => `${c}:${m}`).join(' / ') },
    { k: 'worker', v: String(cfg.worker) },
    { k: 'task_max_attempts', v: String(cfg.task_max_attempts) },
  ];
  renderTable($('#config-table'), [
    { header: '配置项', render: (r) => `<span class="mono">${escapeHtml(r.k)}</span>` },
    { header: '生效值', render: (r) => `<span class="mono">${escapeHtml(r.v)}</span>` },
  ], rows);
}

function renderTables(db) {
  $('#db-note').textContent = `${db.path} · ${db.size_mb} MB · ${db.tables} 张表 · WAL`;
  const rows = Object.entries(db.rows || {}).map(([name, n]) => ({ name, n }));
  renderTable($('#tables-table'), [
    { header: '表', render: (r) => `<span class="mono">${escapeHtml(r.name)}</span>` },
    { header: '行数', render: (r) => escapeHtml(r.n) },
  ], rows);
}

function renderWorker(data) {
  const w = data.worker || {};
  const llm = data.llm || {};
  const streaks = llm.fail_streak || {};
  const streakText = Object.keys(streaks).length
    ? Object.entries(streaks).map(([t, n]) => `${t}=${n}`).join(', ')
    : '无连续失败';
  $('#worker-body').innerHTML = `
    <div class="status-grid" style="margin-bottom:12px">
      <div class="status-cell"><div class="k">线程</div><div class="v">${w.thread_alive ? 'alive' : 'dead'}</div><div class="note">${escapeHtml(w.started_at || '—')} 启动</div></div>
      <div class="status-cell"><div class="k">轮询</div><div class="v">${w.interval_s ?? '—'}s</div><div class="note">last ${escapeHtml(w.last_poll_at || '—')}</div></div>
      <div class="status-cell"><div class="k">本进程处理</div><div class="v">${w.processed ?? 0}</div><div class="note">失败最终态 ${w.failed ?? 0}</div></div>
      <div class="status-cell"><div class="k">重启中断</div><div class="v">${w.interrupted ?? 0}</div><div class="note">handlers ${w.handlers ?? 0}</div></div>
    </div>
    <p class="note">任务状态：${Object.entries(w.counts || {}).map(([k, v]) => `${k}=${v}`).join(' · ') || '无任务'}</p>
    <p class="note">模型通道：mode=${escapeHtml(llm.mode || '—')} · key=${llm.key_present ? 'present' : 'absent'} · 连续失败：${escapeHtml(streakText)}</p>
    ${llm.need_human?.length ? `<div class="alert warn"><span class="ttl">已转人工</span>${escapeHtml(llm.need_human.join(', '))}</div>` : ''}
  `;
}

async function loadEvents() {
  const query = `/api/v1/m0/events?size=50${filterType ? `&type=${encodeURIComponent(filterType)}` : ''}`;
  const body = await api(query);
  renderTable($('#events-table'), [
    { header: 'ID', key: 'id', render: (r) => `<span class="mono">${escapeHtml(r.id)}</span>` },
    { header: '时间', render: (r) => escapeHtml(fmtTime(r.created_at)) },
    { header: '类型', render: (r) => `<span class="mono">${escapeHtml(r.type)}</span>` },
    { header: '对象', render: (r) => `${escapeHtml(r.ref_type || '—')}${r.ref_id ? ' #' + escapeHtml(r.ref_id) : ''}` },
    { header: '操作者', render: (r) => pill(r.actor, 'ink') },
    { header: '载荷', render: (r) => escapeHtml(shortJson(r.payload, 160)) },
  ], body.data || [], '还没有事件。');
  $('#meta').textContent = `${body.meta.total} 条事件 · 只追加不修改`;
}

function renderConnectors(data) {
  const a = data.ali1688 || {};
  const t = data.tiktok || {};
  const m = data.model || {};
  const caps = Object.entries(a.capabilities || {}).map(([k, on]) => `<span class="pill ${on ? 'ok' : 'warn'}">${escapeHtml(k)} ${on ? '开' : '未开'}</span>`).join(' ');
  const tok = a.access_token_present ? '已存' : '待补';
  $('#connectors-panel').innerHTML = `
    <div class="status-grid">
      <div class="status-cell">
        <div class="k">1688 开放平台</div>
        <div class="v">${a.configured ? '已配置' : '未配置'}</div>
        <div class="note">mode=${escapeHtml(a.mode || '—')} · AppKey ${escapeHtml(a.app_key || '待补')} · Token ${tok}</div>
        <div class="note" style="margin-top:6px">${caps}</div>
        <div class="note" style="margin-top:6px">${escapeHtml(a.boundary || '')}</div>
      </div>
      <div class="status-cell">
        <div class="k">TikTok</div>
        <div class="v">${escapeHtml(t.label || '未接入')}</div>
        <div class="note">真实调用：${t.live_calls ? '开' : '关'} · status=${escapeHtml(t.status || '—')}</div>
        <div class="note" style="margin-top:6px">${escapeHtml(t.note || '')}</div>
        <div class="note" style="margin-top:6px">学员自填：${(t.requires || []).map((x) => escapeHtml(x)).join(' / ')}</div>
      </div>
      <div class="status-cell">
        <div class="k">模型通道</div>
        <div class="v">${m.mock ? '演示模式' : '真实通道'}</div>
        <div class="note">mode=${escapeHtml(m.mode || '—')} · key=${m.key_present ? '已配置' : '未配置'}</div>
        <div class="note" style="margin-top:6px">没 Key 时不伪造分析；填 ARK_API_KEY 后重启。</div>
      </div>
    </div>
    <p class="note" style="margin-top:10px">1688 凭证写 <span class="mono">.env</span> 的 ALI1688_APP_KEY / APP_SECRET / ACCESS_TOKEN；开通的买家接口填 ALI1688_READ_APIS。TikTok 本机不接；学员在自己的 .env / 自己的店铺系统里填凭证。</p>`;
}

async function load() {
  try {
    const body = await api('/api/v1/m0/system_status');
    renderConfig(body.data.config || {});
    renderTables(body.data.db || {});
    renderWorker(body.data);
    try { renderConnectors((await api('/api/v1/ops/connectors')).data); } catch { $('#connectors-panel').textContent = '连接器状态读取失败'; }
    await loadEvents();
  } catch (err) {
    showError($('#config-table'), err, '诊断读取失败');
  }
}

$('#filter-btn').addEventListener('click', () => {
  filterType = $('#type-filter').value.trim();
  loadEvents();
});
$('#type-filter').addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter') { filterType = ev.currentTarget.value.trim(); loadEvents(); }
});
$('#export-btn').addEventListener('click', () => exportCsv('events'));

load();
