/* P4/P5 共享前端工具：请求、表格、提示。不依赖任何第三方库。 */

export async function api(path, options = {}) {
  const body = await apiEnvelope(path, options);
  return body.data;
}

export async function apiEnvelope(path, options = {}) {
  const opts = { cache: 'no-store', ...options };
  if (opts.body && typeof opts.body !== 'string' && !(opts.body instanceof FormData)) {
    opts.headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, opts);
  let body = null;
  try { body = await resp.json(); } catch (e) { body = null; }
  if (!resp.ok || !body || body.ok === false) {
    const msg = (body && body.error && body.error.message) || `${resp.status} ${resp.statusText}`;
    const hint = (body && body.error && body.error.hint) || '';
    throw new Error(msg + (hint ? `（${hint}）` : ''));
  }
  return body;
}

export function esc(value) {
  return String(value == null ? '—' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

export function n(value) {
  if (value == null || value === '') return '—';
  if (typeof value === 'number') return value.toLocaleString('en-US');
  const num = Number(value);
  return Number.isFinite(num) ? num.toLocaleString('en-US') : esc(value);
}

export function money(value, currency = '') {
  if (value == null || value === '') return '—';
  const num = Number(value);
  if (!Number.isFinite(num)) return esc(value);
  return `${currency ? currency + ' ' : ''}${num.toFixed(2)}`;
}

export function pct(value) {
  if (value == null || value === '') return '—';
  const num = Number(value);
  return Number.isFinite(num) ? `${num.toFixed(2)}%` : esc(value);
}

export function chip(value, kind = '') {
  return `<span class="p4-chip ${kind}">${esc(value)}</span>`;
}

export function toast(message, kind = '') {
  let root = document.querySelector('.toast-root');
  if (!root) {
    root = document.createElement('div');
    root.className = 'toast-root';
    document.body.appendChild(root);
  }
  const node = document.createElement('div');
  node.className = `toast ${kind}`;
  node.textContent = message;
  root.appendChild(node);
  setTimeout(() => node.remove(), 3600);
}

export function table(el, columns, rows, empty = '暂无数据') {
  if (!el) return;
  if (!rows || !rows.length) {
    el.innerHTML = `<table class="p4-table"><tbody><tr><td class="empty">${esc(empty)}</td></tr></tbody></table>`;
    return;
  }
  const head = columns.map(c => `<th>${esc(c.label)}</th>`).join('');
  const body = rows.map(row => `<tr>${columns.map(c => `<td class="${c.cls || ''}">${c.render ? c.render(row) : esc(row[c.key])}</td>`).join('')}</tr>`).join('');
  el.innerHTML = `<div style="overflow:auto"><table class="p4-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

export function statusChip(value) {
  const v = String(value || '');
  if (['published', 'live', 'valid', 'pass', 'passed', 'ok'].includes(v)) return chip(v, 'ok');
  if (['failed', 'blocked', 'rejected', 'mismatch', 'rework', 'E_REVIEW_REWORK_TWICE'].includes(v)) return chip(v, 'bad');
  if (['preparing', 'publishing', 'awaiting_confirm', 'pending', 'scheduled'].includes(v)) return chip(v, 'warn');
  return chip(v);
}

export function dateTime(value) {
  if (!value) return '—';
  try {
    return new Date(value).toLocaleString('zh-CN', { hour12: false });
  } catch (e) { return esc(value); }
}
