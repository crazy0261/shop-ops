import { api, renderTable, fmtTime, pill, showError, exportCsv, toast, escapeHtml, shortJson } from '/app.js';

const $ = (sel) => document.querySelector(sel);
let statusFilter = '';
let handlers = [];

const STATUS_PILL = {
  pending: ['pending', 'warn'],
  running: ['running', 'ink'],
  done: ['done', 'ok'],
  failed: ['failed', 'bad'],
  interrupted: ['interrupted', 'warn'],
  cancelled: ['cancelled', 'muted'],
};

async function loadTypes() {
  const body = await api('/api/v1/m0/task_types');
  handlers = body.data.handlers || [];
  $('#task-type').innerHTML = handlers
    .map((h) => `<option value="${escapeHtml(h.type)}">${escapeHtml(h.type)}　·　${escapeHtml(h.description || '')}</option>`)
    .join('');
  if (handlers.some((h) => h.type === 'core.echo')) $('#task-type').value = 'core.echo';
}

async function loadTasks() {
  try {
    const query = `/api/v1/m0/tasks?size=40${statusFilter ? `&status=${statusFilter}` : ''}`;
    const body = await api(query);
    renderTable($('#tasks-table'), [
      { header: 'ID', render: (r) => `<span class="mono">#${escapeHtml(r.id)}</span>` },
      { header: '类型', render: (r) => `<span class="mono">${escapeHtml(r.type)}</span>` },
      {
        header: '状态',
        render: (r) => {
          const [label, kind] = STATUS_PILL[r.status] || [r.status, ''];
          return pill(label, kind);
        },
      },
      { header: '尝试', render: (r) => `${escapeHtml(r.attempts)}/3` },
      { header: '创建', render: (r) => escapeHtml(fmtTime(r.created_at)) },
      { header: '更新', render: (r) => escapeHtml(fmtTime(r.updated_at)) },
      { header: '载荷', render: (r) => escapeHtml(shortJson(r.payload, 90)) },
      {
        header: '操作',
        render: (r) => (['pending', 'failed'].includes(r.status)
          ? `<button class="btn ghost small" data-retry="${escapeHtml(r.id)}" type="button">重排</button>`
          : '<span class="note">—</span>'),
      },
    ], body.data || [], '还没有任务。上面建一个 core.echo 试试。');

    $('#meta').textContent = `${body.meta.total} 条 · 过滤：${statusFilter || '全部'} · 每 3s 自动刷新`;

    for (const btn of document.querySelectorAll('[data-retry]')) {
      btn.addEventListener('click', async () => {
        try {
          await api('/api/v1/m0/task_retry', { method: 'POST', body: { id: Number(btn.dataset.retry) } });
          toast(`任务 #${btn.dataset.retry} 已重排为 pending`, 'ok');
          loadTasks();
        } catch (err) {
          toast(`${err.code} ${err.message}｜${err.hint}`, 'bad');
        }
      });
    }
  } catch (err) {
    showError($('#tasks-table'), err, '任务读取失败');
  }
}

async function createTask(type, payloadText) {
  let payload;
  try {
    payload = JSON.parse(payloadText || '{}');
  } catch (err) {
    toast(`payload 不是合法 JSON：${err.message}`, 'bad');
    return;
  }
  try {
    const body = await api('/api/v1/m0/task_create', { method: 'POST', body: { type, payload } });
    toast(`任务 #${body.data.id} 已入队`, 'ok');
    loadTasks();
  } catch (err) {
    toast(`${err.code} ${err.message}｜${err.hint}`, 'bad');
  }
}

$('#create').addEventListener('click', () => createTask($('#task-type').value, $('#payload').value));
$('#boom').addEventListener('click', () => createTask('core.boom', { message: '验收用：验证 3 次重试与 failed' }));

$('#filters').addEventListener('click', (ev) => {
  const btn = ev.target.closest('[data-status]');
  if (!btn) return;
  statusFilter = btn.dataset.status || '';
  for (const node of document.querySelectorAll('#filters [data-status]')) {
    node.classList.toggle('active', node === btn);
    node.style.borderColor = node === btn ? 'var(--ink)' : '';
  }
  loadTasks();
});

$('#export').addEventListener('click', () => exportCsv('tasks'));

(async () => {
  await loadTypes();
  await loadTasks();
  setInterval(() => { if (document.visibilityState === 'visible') loadTasks(); }, 3000);
})();
