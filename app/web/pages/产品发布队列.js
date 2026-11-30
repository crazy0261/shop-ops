import '/nav.js';
import { api, toast, escapeHtml } from '/app.js';

const $ = (id) => document.getElementById(id);
const WS = new URLSearchParams(location.search).get('workspace_id') || '';
const withWs = (path) => (WS ? `${path}${path.includes('?') ? '&' : '?'}workspace_id=${encodeURIComponent(WS)}` : path);

const state = {
  rows: [], counts: { queue: 0, running: 0, live: 0, problem: 0, total: 0 },
  platform: null, running: false, busy: false, pace: 20, timer: null, nextAt: 0,
};

/* ---------------- 小工具 ---------------- */

const num = (v) => (v == null ? '0' : String(v));
const asset = (id) => (id ? `/api/v1/m2/asset?id=${id}` : '');
const archive = (pid) => `/pages/商品档案.html?product_id=${pid}`;

function when(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return escapeHtml(String(iso));
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const hm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  if (sameDay) return `今天 ${hm}`;
  return `${d.getMonth() + 1}/${d.getDate()} ${hm}`;
}

const money = (row) => {
  if (!row.price) return '价格待补';
  return `$${escapeHtml(String(row.price))} ${escapeHtml(row.currency || 'USD')}`;
};

/* ---------------- 渲染 ---------------- */

function rowActions(row) {
  const act = (key, label, cls = 'ghost') =>
    `<button class="v3-btn small ${cls}" type="button" data-act="${key}" data-id="${row.id}">${label}</button>`;
  if (row.status === 'ready' || row.status === 'queued') return act('remove', '移出队列');
  if (row.status === 'submitted' || row.status === 'filled') return act('sync', '立即同步');
  if (row.status === 'paused' || row.status === 'rejected' || row.status === 'failed') return act('retry', '重试', '');
  if (row.status === 'live') return `<a class="v3-btn small ghost" href="${archive(row.product_id)}">看档案</a>`;
  return '';
}

function renderRows() {
  const body = $('rows');
  const table = document.querySelector('.pq-table');
  const empty = $('empty');
  if (!state.rows.length) {
    body.innerHTML = '';
    table.hidden = true;
    empty.hidden = false;
    return;
  }
  table.hidden = false;
  empty.hidden = true;
  body.innerHTML = state.rows.map((row, i) => {
    const img = row.thumb_asset_id
      ? `<img class="pq-thumb" src="${asset(row.thumb_asset_id)}" alt="" loading="lazy" />`
      : `<span class="pq-thumb is-empty">无图</span>`;
    const sub = [
      row.product_title && row.product_title !== row.title ? row.product_title : '',
      `#${row.id}`,
      row.tiktok_product_id || '',
    ].filter(Boolean).map(escapeHtml).join(' · ');
    return `<tr class="pq-row t-${escapeHtml(row.tone || '')}" data-id="${row.id}">
      <td class="pq-thumb-col">${img}</td>
      <td>
        <div class="pq-title" title="${escapeHtml(row.title)}">${escapeHtml(row.title || '未命名 Listing')}</div>
        <div class="pq-sub">${sub}</div>
      </td>
      <td>
        <div class="pq-sku">${escapeHtml(row.sku || 'SKU 待补')}</div>
        <div class="pq-sub">${money(row)}</div>
      </td>
      <td><span class="pq-status t-${escapeHtml(row.tone || '')}" data-ord="${i + 1}">${escapeHtml(row.status_label)}</span></td>
      <td class="pq-time">${when(row.updated_at)}</td>
      <td class="pq-act-col">${rowActions(row)}</td>
    </tr>`;
  }).join('');

  body.querySelectorAll('[data-act]').forEach((btn) => {
    btn.addEventListener('click', () => queueAction(btn.dataset.act, Number(btn.dataset.id), btn));
  });
}

function renderCounts() {
  const c = state.counts || {};
  $('n-queue').textContent = num(c.queue);
  $('n-running').textContent = num(c.running);
  $('n-live').textContent = num(c.live);
  $('n-problem').textContent = num(c.problem);
  $('btn-run').disabled = !(c.queue || c.running) && !state.running;
}

function renderMode() {
  const p = state.platform || {};
  const sandbox = p.sandbox !== false;
  const el = $('mode');
  el.textContent = sandbox ? '沙箱模式' : '真实店铺';
  el.classList.toggle('is-sandbox', sandbox);
  el.title = p.note || (sandbox ? '提交只写沙箱引用，不是真实店铺数据' : '已接真实店铺 API');
}

function defaultTip() {
  const c = state.counts || {};
  if (state.running) return;
  if (!c.total) return '队列是空的，先从商品档案确认商品。';
  if (!c.queue && !c.running) return `没有待上传的商品，已上架 ${num(c.live)} 条。`;
  return `点「开始上传」，${num(c.queue)} 条排队商品会按 ${state.pace} 秒一条传。`;
}

/* ---------------- 数据 ---------------- */

async function load(opts = {}) {
  try {
    const { data, meta } = await api(withWs('/api/v1/m3/publish_queue'));
    state.rows = data || [];
    state.counts = meta.counts || state.counts;
    state.platform = meta.platform || state.platform;
    renderRows(); renderCounts(); renderMode();
    if (!state.running && !opts.keepTip) $('tip').textContent = defaultTip();
  } catch (err) {
    $('tip').textContent = `读取队列失败：${err.message || '未知错误'}`;
    toast(err.message || '读取队列失败', 'bad');
  }
}

/* ---------------- 开始 / 暂停 ---------------- */

function setRunning(on) {
  state.running = on;
  $('btn-run').textContent = on ? '暂停上传' : '开始上传';
  $('btn-run').classList.toggle('is-running', on);
  document.body.classList.toggle('pq-running', on);
}

function stopRun(msg) {
  clearTimeout(state.timer);
  state.timer = null;
  setRunning(false);
  load({ keepTip: true });
  if (msg) $('tip').textContent = msg;
}

function waitNext() {
  clearTimeout(state.timer);
  state.nextAt = Date.now() + state.pace * 1000;
  state.timer = setTimeout(tick, state.pace * 1000);
}

async function tick() {
  if (!state.running || state.busy) return;
  state.busy = true;
  $('tip').textContent = '正在上传下一条…';
  try {
    const { data, meta } = await api(withWs('/api/v1/m3/publish_queue_step'), { method: 'POST', body: {} });
    state.counts = (meta && meta.counts) || state.counts;
    await load({ keepTip: true });
    if (!data || data.empty) { stopRun('队列是空的。'); return; }

    if (data.blocked) {
      toast(data.message || '这一条没过复检，退回商品档案了', 'warn');
      const leftBlocked = (state.counts.queue || 0) + (state.counts.running || 0);
      if (!leftBlocked) { stopRun('这一轮结束：有商品退回档案，补齐后再开始。'); return; }
      $('tip').textContent = '这一条退回档案了，接着传下一条…';
      waitNext();
      return;
    }

    const left = (state.counts.queue || 0) + (state.counts.running || 0);
    if (!left) { stopRun(`这一轮传完了：已上架 ${num(state.counts.live)} 条。`); return; }
    waitNext();
  } catch (err) {
    await load({ keepTip: true });
    stopRun(`已停下：${err.message || '上传失败'}。处理好这一条再点开始。`);
    toast(err.message || '上传失败', 'bad');
  } finally {
    state.busy = false;
  }
}

function startRun() {
  const c = state.counts || {};
  if (!(c.queue || c.running)) { toast('队列里没有要上传的商品', 'info'); return; }
  setRunning(true);
  tick();
}

/* ---------------- 单条操作 ---------------- */

async function queueAction(act, id, btn) {
  if (state.busy) return;
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = '处理中…';
  try {
    if (act === 'remove') {
      await api(withWs('/api/v1/m3/publish_queue_remove'), { method: 'POST', body: { listing_id: id } });
      toast('已移出队列，商品还在档案里', 'info');
    } else if (act === 'retry') {
      const res = await api(withWs('/api/v1/m3/publish_queue_retry'), { method: 'POST', body: { listing_id: id } });
      const d = res.data || {};
      if (d.blocked) toast(`还差 ${(d.missing || []).length} 项，回档案补齐再重试`, 'warn');
      else toast('已回到队列', 'ok');
    } else if (act === 'sync') {
      await api(withWs('/api/v1/m3/publish_queue_step'), { method: 'POST', body: { listing_id: id } });
      toast('已同步平台状态', 'ok');
    }
    await load();
  } catch (err) {
    toast(err.message || '操作失败', 'bad');
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

/* ---------------- 事件 ---------------- */

$('btn-run').addEventListener('click', () => {
  if (state.running) stopRun('已暂停。'); else startRun();
});

$('pace').addEventListener('change', () => {
  state.pace = Math.max(5, Number($('pace').value) || 20);
  localStorage.setItem('pq_pace', String(state.pace));
  if (!state.running) $('tip').textContent = defaultTip();
  else waitNext();
});

setInterval(() => {
  if (!state.running || state.busy || !state.nextAt) return;
  const left = Math.max(0, Math.ceil((state.nextAt - Date.now()) / 1000));
  $('tip').textContent = left > 0
    ? `下一条 ${left} 秒后上传 · 还剩 ${num(state.counts.queue)} 条排队`
    : '马上下一条…';
}, 1000);

/* ---------------- 启动 ---------------- */

const saved = Number(localStorage.getItem('pq_pace'));
if (saved >= 5) {
  state.pace = saved;
  $('pace').value = String(saved);
}
load();
