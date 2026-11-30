/* 页面公共工具：接口请求、表格渲染、CSV 导出、提示。所有页面共用这一份。 */

export class ApiError extends Error {
  constructor(code, message, hint, status) {
    super(message);
    this.code = code;
    this.hint = hint;
    this.status = status;
  }
}

export async function api(path, options = {}) {
  const opts = Object.assign({ headers: {} }, options);
  if (opts.body && typeof opts.body !== 'string') {
    opts.body = JSON.stringify(opts.body);
    opts.headers['Content-Type'] = opts.headers['Content-Type'] || 'application/json';
  }
  let resp;
  try {
    resp = await fetch(path, opts);
  } catch (err) {
    throw new ApiError('E_NETWORK', '连不上本机服务（127.0.0.1:8790）', '确认终端里 python app/server.py 还在跑；端口被占时改 .env 的 WORKBENCH_PORT', 0);
  }
  let body;
  try {
    body = await resp.json();
  } catch (err) {
    throw new ApiError('E_BAD_JSON', `服务返回的不是 JSON（HTTP ${resp.status}）`, '看服务端终端报错；多半是后端异常被吞了', resp.status);
  }
  if (!body.ok) {
    const error = body.error || {};
    throw new ApiError(error.code || 'E_UNKNOWN', error.message || '请求失败', error.hint || '', resp.status);
  }
  return body;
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
  setTimeout(() => node.remove(), 3200);
}

export function el(tag, attrs = {}, html = '') {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else node.setAttribute(k, v);
  }
  if (html) node.innerHTML = html;
  return node;
}

export function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function pill(text, kind = '') {
  return `<span class="pill ${kind}">${escapeHtml(text)}</span>`;
}

export function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

export function shortJson(value, max = 120) {
  const text = typeof value === 'string' ? value : JSON.stringify(value ?? {});
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

/**
 * 统一表格渲染。
 * columns = [{ header, key?, render? }]
 */
export function renderTable(container, columns, rows, emptyText = '暂无数据') {
  const table = el('table', { class: 'grid' });
  const thead = el('thead');
  const tr = el('tr');
  for (const col of columns) tr.appendChild(el('th', {}, col.header));
  thead.appendChild(tr);
  table.appendChild(thead);

  const tbody = el('tbody');
  if (!rows || rows.length === 0) {
    const row = el('tr');
    const cell = el('td', { colspan: String(columns.length), class: 'empty' });
    cell.textContent = emptyText;
    row.appendChild(cell);
    tbody.appendChild(row);
  } else {
    for (const item of rows) {
      const row = el('tr');
      for (const col of columns) {
        const cell = el('td', { class: col.class || '' });
        if (col.render) cell.innerHTML = col.render(item);
        else cell.textContent = escapeHtml(item[col.key] ?? '');
        row.appendChild(cell);
      }
      tbody.appendChild(row);
    }
  }
  table.appendChild(tbody);
  container.innerHTML = '';
  container.appendChild(table);
  return table;
}

export async function exportCsv(kind) {
  try {
    const body = await api(`/api/v1/m0/export_csv?kind=${encodeURIComponent(kind)}`);
    toast(`已导出 ${body.data.rows} 行：${body.data.name}`, 'ok');
    window.location.href = body.data.url;
  } catch (err) {
    toast(`${err.code} ${err.message}｜${err.hint}`, 'bad');
  }
}

export function showError(container, err, title = '被拦住了') {
  if (!container) return;
  container.innerHTML = `
    <div class="alert">
      <span class="ttl">${escapeHtml(title)}：${escapeHtml(err.code || 'E_UNKNOWN')}</span>
      ${escapeHtml(err.message || String(err))}
      ${err.hint ? `<div class="note" style="color:#8c3a32">怎么办：${escapeHtml(err.hint)}</div>` : ''}
    </div>`;
}

export function clear(container) {
  if (container) container.innerHTML = '';
}

export function jsonBlock(container, data) {
  const pre = el('pre', { class: 'code' });
  pre.textContent = typeof data === 'string' ? data : JSON.stringify(data, null, 2);
  container.innerHTML = '';
  container.appendChild(pre);
}

export async function getHealth() {
  const resp = await fetch('/health', { cache: 'no-store' });
  return resp.json();
}
