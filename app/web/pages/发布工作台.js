import { api, apiEnvelope, esc, n, toast, table, chip, statusChip } from './p4p5-common.js';

const $ = (id) => document.getElementById(id);
const state = { plans: [], accounts: [], detail: null, calendar: [], status: {}, quota: null };

const PLATFORM_LABEL = { tiktok: 'TikTok', instagram: 'Instagram' };

function fmtDay(iso) {
  if (!iso) return '—';
  const d = new Date(`${iso}T12:00:00`);
  const wd = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'][d.getDay()];
  return `${iso.slice(5)} ${wd}`;
}

function fmtTime(iso) {
  if (!iso) return '—';
  const m = String(iso).match(/T(\d{2}:\d{2})/);
  return m ? m[1] : String(iso).slice(11, 16);
}

function platformChip(p) {
  return chip(PLATFORM_LABEL[p] || p, p === 'instagram' ? 'warn' : '');
}

function renderCalendar(days) {
  if (!days || !days.length) { $('calendar').innerHTML = '<div class="p4-note">暂无日历数据</div>'; return; }
  $('calendar').innerHTML = days.map(d => `<div class="p4-cal-day">
    <div class="p4-cal-date"><span>${esc(fmtDay(d.date))}</span><span>${n((d.plans || []).length)}</span></div>
    ${(d.plans || []).map(p => `<div class="p4-cal-plan ${esc(p.status)}" data-plan-id="${p.id}">
      <span class="n">${esc(fmtTime(p.scheduled_at))} ${platformChip(p.platform)}</span>
      <span class="s">${esc(p.account_handle || '')} · ${esc(p.plan_no || '')}</span>
      <span class="s">${esc(p.status || '')} / ${esc(p.remote_status || '')}</span>
    </div>`).join('') || '<span class="mini">空</span>'}
  </div>`).join('');
  const total = days.reduce((sum, d) => sum + (d.plans || []).length, 0);
  $('cal-note').textContent = `${days.length} 天 · ${n(total)} 条计划 · 点击条目查看预检`;
}

function renderPlanTable(rows) {
  const cols = [
    { label: '计划号', render: r => `<a href="#" class="mono" data-view="${r.id}">${esc(r.plan_no)}</a>` },
    { label: '平台', render: r => platformChip(r.platform) },
    { label: '账号', render: r => `<span class="mono">${esc(r.account_handle)}</span><div class="muted">${esc(r.content_type)}</div>` },
    { label: '排期', render: r => `<span class="mono">${esc(String(r.scheduled_at || '').slice(0, 16).replace('T', ' '))}</span><div class="muted">${esc(r.scheduled_timezone || '')}</div>` },
    { label: '本地状态', render: r => statusChip(r.status) },
    { label: '远端状态', render: r => statusChip(r.remote_status) },
    { label: '预检', render: r => r.preflight && Object.keys(r.preflight).length ? (r.preflight.passed ? chip('passed', 'ok') : chip(`blocking ${r.preflight.blocking_count || 0}`, 'bad')) : '<span class="muted">未跑</span>' },
    { label: '证据', render: r => r.evidence && r.evidence.evidence_path ? `<a href="/api/v1/m7/evidence?plan_id=${r.id}" target="_blank" class="mono">JSON</a>` : '<span class="muted">—</span>' },
    { label: '操作', render: r => `<div class="p4-actions">
      <button class="btn ghost xs" data-view="${r.id}" type="button">查看</button>
      ${['draft', 'ready'].includes(r.status) ? `<button class="btn ghost xs" data-preflight="${r.id}" type="button">预检</button>` : ''}
      ${r.status === 'ready' ? `<button class="btn xs" data-publish="${r.id}" type="button">沙箱发布</button>` : ''}
      ${r.status === 'ready' ? `<button class="btn ghost xs" data-prepare="${r.id}" type="button">浏览器交接</button>` : ''}
      ${r.status === 'preparing' ? `<button class="btn xs" data-done="${r.id}" type="button">回填人工结果</button>` : ''}
    </div>` },
  ];
  table($('plan-table'), cols, rows, '还没有发布计划；点“建 21+1+6 演示种子”或从视频生产线交接。');
  $('plan-meta').textContent = `${n(rows.length)} 条 · 双平台分开统计`;
}

function renderQuota(q) {
  state.quota = q;
  $('quota-date').textContent = q && q.date ? q.date : '—';
  if (!q || !q.accounts) { table($('quota-table'), [], [], '暂无配额'); return; }
  const cols = [
    { label: '平台', render: r => platformChip(r.platform) },
    { label: '账号', render: r => `<span class="mono">${esc(r.handle)}</span><div class="muted">${esc(r.label || '')}</div>` },
    { label: '上限', render: r => n(r.limit), cls: 'num' },
    { label: '已用', render: r => n(r.used), cls: 'num' },
    { label: '剩余', render: r => r.remaining > 0 ? chip(n(r.remaining), 'ok') : chip('0', 'bad'), cls: 'num' },
  ];
  table($('quota-table'), cols, q.accounts, '暂无账号');
}

function checksHtml(plan) {
  const checks = (plan.preflight && plan.preflight.checks) || [];
  if (!checks.length) return '<p class="mini">还没有预检。点“预检”跑 12 项；不过就不发布。</p>';
  return `<div style="overflow:auto"><table class="p4-table"><thead><tr><th>#</th><th>检查项</th><th>结果</th><th>计划值</th><th>修法</th></tr></thead><tbody>
    ${checks.map((c, i) => `<tr>
      <td class="mono">${i + 1}</td><td>${esc(c.name)}</td><td>${statusChip(c.status)}</td>
      <td><span class="mono" style="font-size:10px">${esc(JSON.stringify(c.plan_value))}</span></td>
      <td>${c.status === 'ok' ? '<span class="muted">—</span>' : esc(c.fix)}</td>
    </tr>`).join('')}
  </tbody></table></div>
  <p class="mini" style="margin-top:6px">${plan.preflight.passed ? '<span class="ok">12 项通过（pending 项单独标注，不算 blocked）</span>' : '有 blocked/mismatch，不能发布。'}</p>`;
}

function evidenceHtml(plan) {
  if (!plan.evidence || !Object.keys(plan.evidence).length) return '';
  const path = plan.evidence.evidence_path || '—';
  return `<div class="p4-note ${plan.evidence.simulated ? 'warn' : 'ok'}">
    <strong>证据文件：</strong><span class="mono">${esc(path)}</span><br>
    <span class="mono">simulated=${esc(String(plan.evidence.simulated))} · platform_ref=${esc(plan.evidence.platform_ref || '—')}</span>
    <div class="p4-json" style="margin-top:6px">${esc(JSON.stringify(plan.evidence, null, 2)).slice(0, 2200)}</div>
  </div>`;
}

function renderDetail(plan) {
  state.detail = plan;
  $('detail-meta').textContent = `${plan.plan_no} · ${PLATFORM_LABEL[plan.platform] || plan.platform}`;
  const media = (plan.media || [])[0] || {};
  $('plan-detail').innerHTML = `
    <div class="toolbar" style="margin-bottom:8px">
      ${platformChip(plan.platform)} ${statusChip(plan.status)} ${statusChip(plan.remote_status)}
      <span class="hint mono">${esc(plan.plan_no)} · v${plan.version || 1}</span>
    </div>
    <div class="p4-note">
      <strong>${esc(plan.account_handle)}</strong> · ${esc(plan.content_type)} · ${esc(plan.scheduled_at || '—')} (${esc(plan.scheduled_timezone || '—')})<br>
      文案：${esc(plan.caption || '—')}<br>
      <span class="mono">media: ${esc(media.path || '—')} · ${esc(String(media.sha256 || '').slice(0, 16))} · ${esc(media.kind || '')}</span>
      ${plan.platform === 'instagram' ? '<div class="mini" style="margin-top:5px">IG 商品标签权限不足：product_tag_unavailable；不假装已挂商品。</div>' : ''}
    </div>
    ${checksHtml(plan)}
    ${evidenceHtml(plan)}
    ${plan.status === 'preparing' ? `<form class="p4-form" id="browser-form" style="margin-top:9px">
      <div class="field full"><label for="browser-url">人工发布后的帖子 URL / ID</label><input id="browser-url" placeholder="https://www.tiktok.com/@.../video/..." /></div>
      <div class="field full"><label for="browser-shot">截图路径（项目内相对路径，可选，但要留证）</label><input id="browser-shot" placeholder="data/uploads/shot.png" /></div>
      <div class="actions"><button class="btn" type="submit">回填人工结果</button></div>
    </form>` : ''}
    <div class="p4-actions" style="margin-top:9px">
      ${['draft', 'ready'].includes(plan.status) ? `<button class="btn ghost" data-preflight="${plan.id}" type="button">跑 12 项预检</button>` : ''}
      ${plan.status === 'ready' ? `<button class="btn" data-publish="${plan.id}" type="button">沙箱发布（需确认）</button>` : ''}
      ${plan.status === 'ready' ? `<button class="btn ghost" data-prepare="${plan.id}" type="button">生成浏览器交接单</button>` : ''}
    </div>`;
}

async function loadStatus() {
  const s = await api('/api/v1/m7/publish_status');
  state.status = s;
  const counts = s.counts || {};
  $('kpi-total').textContent = n(s.total);
  $('kpi-tt').textContent = n((counts.tiktok || {}).published || 0);
  $('kpi-ig').textContent = n((counts.instagram || {}).ready || 0);
  const awaiting = Object.values(counts).reduce((sum, c) => sum + Number(c.preparing || 0), 0);
  $('kpi-awaiting').textContent = n(awaiting);
}

async function loadAccounts() {
  state.accounts = await api('/api/v1/m7/accounts');
  fillAccountSelect();
}

function fillAccountSelect() {
  const platform = $('new-platform').value;
  const options = state.accounts.filter(a => a.platform === platform)
    .map(a => `<option value="${esc(a.handle)}">${esc(a.handle)} · ${esc(a.label || '')} · ${n(a.daily_limit)}/日</option>`);
  $('new-account').innerHTML = options.join('') || '<option value="">无测试账号</option>';
}

async function loadPlans(selectId) {
  const q = new URLSearchParams({ page: '1', size: '200' });
  if ($('filter-platform').value) q.set('platform', $('filter-platform').value);
  if ($('filter-status').value) q.set('status', $('filter-status').value);
  const payload = await apiEnvelope(`/api/v1/m7/plans?${q}`);
  const rows = payload.data;
  const meta = payload.meta;
  state.plans = rows;
  renderPlanTable(rows);
  if (selectId) await loadDetail(selectId);
  else if (state.detail) {
    const found = rows.find(p => Number(p.id) === Number(state.detail.id));
    if (found) renderDetail(found);
  } else if (rows.length) {
    await loadDetail(rows[0].id);
  }
  $('plan-message').textContent = `共 ${n(meta.total)} 条`;
}

async function loadDetail(id) {
  const plan = await api(`/api/v1/m7/plan?id=${id}`);
  renderDetail(plan);
  $('plan-message').textContent = `已选 ${plan.plan_no}`;
}

async function loadCalendar() {
  const q = new URLSearchParams({ start: $('cal-start').value || '2026-01-15', days: '7' });
  const days = await api(`/api/v1/m7/calendar?${q}`);
  state.calendar = days;
  renderCalendar(days);
}

async function loadQuota() {
  const q = await api('/api/v1/m7/quota?day=2026-01-15');
  renderQuota(q);
}

async function refresh() {
  await Promise.all([loadStatus(), loadPlans(state.detail ? state.detail.id : null), loadCalendar()]);
}

async function actPreflight(id) {
  try {
    const r = await api('/api/v1/m7/plan_preflight', { method: 'POST', body: { plan_id: id } });
    toast(r.passed ? `预检通过（${r.checks.length} 项）` : `预检未过：blocking ${r.blocking_count}`);
    await refresh();
    await loadDetail(id);
  } catch (err) { toast(err.message, 'error'); }
}

async function actPublish(id) {
  if (!window.confirm('只发到沙箱：会写 simulated=true 的 SBX 回执，不是真实平台发帖。确认继续？')) return;
  try {
    const r = await api('/api/v1/m7/plan_publish', { method: 'POST', body: { plan_id: id, confirm: true, channel: 'api', simulate: true } });
    toast(`沙箱回执 ${r.evidence && r.evidence.platform_ref ? r.evidence.platform_ref : ''}；simulated=true`);
    await refresh();
    await loadDetail(id);
  } catch (err) { toast(err.message, 'error'); }
}

async function actPrepare(id) {
  try {
    const r = await api('/api/v1/m7/plan_prepare', { method: 'POST', body: { plan_id: id } });
    toast('已生成浏览器交接单，停在待人工确认');
    await refresh();
    await loadDetail(id);
  } catch (err) { toast(err.message, 'error'); }
}

$('cal-load').addEventListener('click', () => loadCalendar().catch(err => toast(err.message, 'error')));
$('plan-refresh').addEventListener('click', () => loadPlans(state.detail ? state.detail.id : null).catch(err => toast(err.message, 'error')));
$('filter-platform').addEventListener('change', () => loadPlans().catch(err => toast(err.message, 'error')));
$('filter-status').addEventListener('change', () => loadPlans().catch(err => toast(err.message, 'error')));
$('new-platform').addEventListener('change', fillAccountSelect);


$('export').addEventListener('click', () => {
  const platform = $('filter-platform').value;
  window.open(`/api/v1/m7/plans_export${platform ? '?platform=' + encodeURIComponent(platform) : ''}`, '_blank');
});

$('plan-table').addEventListener('click', async (e) => {
  const view = e.target.closest('[data-view]');
  const pre = e.target.closest('[data-preflight]');
  const pub = e.target.closest('[data-publish]');
  const prep = e.target.closest('[data-prepare]');
  const done = e.target.closest('[data-done]');
  if (view) { e.preventDefault(); await loadDetail(Number(view.dataset.view)).catch(err => toast(err.message, 'error')); }
  else if (pre) await actPreflight(Number(pre.dataset.preflight));
  else if (pub) await actPublish(Number(pub.dataset.publish));
  else if (prep) await actPrepare(Number(prep.dataset.prepare));
  else if (done) { await loadDetail(Number(done.dataset.done)); $('browser-url').focus(); }
});

$('plan-detail').addEventListener('click', async (e) => {
  const pre = e.target.closest('[data-preflight]');
  const pub = e.target.closest('[data-publish]');
  const prep = e.target.closest('[data-prepare]');
  if (pre) await actPreflight(Number(pre.dataset.preflight));
  else if (pub) await actPublish(Number(pub.dataset.publish));
  else if (prep) await actPrepare(Number(prep.dataset.prepare));
});

$('plan-detail').addEventListener('submit', async (e) => {
  if (e.target.id !== 'browser-form') return;
  e.preventDefault();
  if (!state.detail) return;
  const url = $('browser-url').value.trim();
  if (!url) return toast('人工回填必须写帖子 URL/ID', 'error');
  try {
    const r = await api('/api/v1/m7/browser_mark_done', { method: 'POST', body: {
      plan_id: state.detail.id, post_url: url, screenshot: $('browser-shot').value.trim() || null,
    } });
    toast('人工回填已保存；不是 API 代发');
    await refresh();
    await loadDetail(state.detail.id);
  } catch (err) { toast(err.message, 'error'); }
});

$('calendar').addEventListener('click', (e) => {
  const node = e.target.closest('[data-plan-id]');
  if (!node) return;
  loadDetail(Number(node.dataset.planId)).catch(err => toast(err.message, 'error'));
});

$('create-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const platform = $('new-platform').value;
  const account = $('new-account').value;
  const mediaPath = $('new-media').value.trim();
  if (!account) return toast('先选测试账号', 'error');
  if (!mediaPath) return toast('媒体路径不能为空', 'error');
  try {
    const plan = await api('/api/v1/m7/plan_create', { method: 'POST', body: {
      platform, account_handle: account, content_type: 'video',
      media: [{ path: mediaPath, kind: 'video' }],
      caption: $('new-caption').value.trim() || 'Sandbox demo. AI-generated.',
      hashtags: $('new-tags').value.split(',').map(x => x.trim()).filter(Boolean).slice(0, 5),
      translation_zh: '沙箱草稿，非真实发布',
      music_mode: 'original', commercial_disclosure: 'none', ai_label: 'AI-generated',
      scheduled_at: $('new-schedule').value, scheduled_timezone: 'America/Los_Angeles',
    } });
    toast(`草稿 ${plan.plan_no} 已建，未发布`);
    await refresh();
    await loadDetail(plan.id);
  } catch (err) { toast(err.message, 'error'); }
});

(async () => {
  try {
    await Promise.all([loadStatus(), loadAccounts(), loadPlans(), loadCalendar(), loadQuota()]);
  } catch (err) { toast(err.message, 'error'); }
})();
