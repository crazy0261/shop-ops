// P3 三页共用：API、DOM、版权/状态徽章、格式化。只读数据，不内嵌任何假样本。
export const WS = localStorage.getItem('wb_workspace') || 'demo';

export function qs(sel, root = document) { return root.querySelector(sel); }
export function qsa(sel, root = document) { return Array.from(root.querySelectorAll(sel)); }

export function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

export function el(tag, attrs = {}, html = '') {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') node.className = v;
    else if (k === 'dataset') Object.assign(node.dataset, v);
    else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (v !== null && v !== undefined) node.setAttribute(k, v);
  }
  if (html) node.innerHTML = html;
  return node;
}

export async function api(path, options = {}) {
  const headers = { 'Accept': 'application/json', 'X-Workspace-Id': WS, ...(options.headers || {}) };
  let body = options.body;
  if (body && typeof body !== 'string') {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  const resp = await fetch(path.startsWith('/api/') ? path : `/api/v1/m5${path}`, {
    cache: 'no-store', ...options, headers, body,
  });
  let json;
  try { json = await resp.json(); } catch { throw new Error(`HTTP ${resp.status}，返回不是 JSON`); }
  if (!resp.ok || !json.ok) {
    const err = json.error || {};
    const error = new Error(err.message || `HTTP ${resp.status}`);
    error.code = err.code; error.hint = err.hint; error.detail = err.detail;
    throw error;
  }
  return json.data;
}

export function toast(message, kind = '') {
  let root = qs('.p3-toast-root');
  if (!root) {
    root = el('div', { class: 'p3-toast-root' });
    root.style.cssText = 'position:fixed;right:18px;bottom:18px;z-index:80;display:flex;flex-direction:column;gap:8px;max-width:420px';
    document.body.appendChild(root);
  }
  const node = el('div', { class: `p3-error ${kind}` }, esc(message));
  if (kind === 'ok') {
    node.style.borderColor = '#b6c9b7'; node.style.background = 'var(--ok-bg)'; node.style.color = 'var(--ok)';
  }
  root.appendChild(node);
  setTimeout(() => node.remove(), 5200);
}

export function fail(err) {
  const hint = err?.hint ? `<br><span style="opacity:.8">${esc(err.hint)}</span>` : '';
  return `<div class="p3-error"><b>${esc(err?.code || 'E_ERROR')}</b> ${esc(err?.message || err)}${hint}</div>`;
}

export function fmt(value, fallback = '—') {
  if (value === null || value === undefined || value === '') return fallback;
  return String(value);
}

export function num(value) {
  if (value === null || value === undefined || value === '') return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (Math.abs(n) >= 1000000) return `${(n / 1000000).toFixed(1)}m`;
  if (Math.abs(n) >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

export function pct(value) {
  if (value === null || value === undefined || value === '') return '—';
  return `${(Number(value) * 100).toFixed(0)}%`;
}

const RIGHTS_LABELS = { unknown: '未知', reference_only: '仅参考', licensed: '已授权', owned: '自有' };
const RIGHTS_CLASS = { unknown: 'warn', reference_only: 'ref', licensed: 'ok', owned: 'ink' };
export function rightsBadge(status) {
  const s = status || 'unknown';
  return `<span class="p3-pill ${RIGHTS_CLASS[s] || 'warn'}">${esc(RIGHTS_LABELS[s] || s)}</span>`;
}
export const RIGHTS = RIGHTS_LABELS;

export function mediaBadge(type) {
  const label = { image: 'Feed', carousel: 'Carousel', reel: 'Reels', video: 'Video' }[type] || (type || '未核');
  return `<span class="p3-pill">${esc(label)}</span>`;
}

export function statusBadge(status) {
  const s = status || 'unknown';
  const map = {
    source: ['warn', '源素材'], draft: ['warn', '草稿'], qa_pending: ['warn', '待 QA'],
    qa_passed: ['ok', 'QA 已过'], qa_failed: ['danger', 'QA 未过'],
    ready: ['ok', 'ready'], published: ['ink', '已发布'], archived: ['', '已归档'],
    done: ['ok', '完成'], partial: ['warn', '部分成功'], failed: ['danger', '失败'],
    queued: ['warn', '排队'], running: ['warn', '运行中'], new: ['', '新样本'],
    reviewed: ['', '已复核'], selected: ['ok', '已选中'], discarded: ['danger', '已弃用'],
    converted: ['ink', '已转图组'],
  };
  const [kind, label] = map[s] || ['', s];
  return `<span class="p3-pill ${kind}">${esc(label)}</span>`;
}

export function aspectClass(label) {
  if (label === '4:5') return 'ratio-45';
  if (label === '1:1') return 'ratio-11';
  if (label === '9:16') return 'ratio-916';
  return 'ratio-other';
}

const EAGER_IMAGES = new URLSearchParams(location.search).has('eager');

export function imageMarkup(item, { ratioClass = 'ratio-11', alt = '' } = {}) {
  const src = item.file_url || item.file || '';
  const lazy = EAGER_IMAGES ? '' : ' loading="lazy"';
  if (src) return `<img src="${esc(src)}" alt="${esc(alt || item.title || item.post_id || '参考图')}"${lazy} decoding="async">`;
  const reason = item.mock ? 'mock 占位：无真实文件' : '未落本地图';
  return `<div class="noimg">${esc(reason)}</div>`;
}

export async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast('已复制链接', 'ok'); }
  catch { toast('浏览器不允许写剪贴板，请手动复制', 'warn'); }
}

export function download(nameUrl) {
  window.open(nameUrl, '_blank', 'noopener');
}
