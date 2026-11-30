/* 顶部导航 + 左侧分区导航（唯一一套，所有页面复用；下游页面不许自建顶栏）
 *
 * v3 口径：顶栏按用户模块逻辑重排，左栏是同一套模块的分组入口。
 * - 品牌区为中性四方格，不带任何既有业务品牌。
 * - 未开放的分区保留入口并标「待补」，不造假页面。
 * - 窄屏（≤1460px）自动把放不下的页签收进「更多」下拉。
 */

export const NAV_ITEMS = [
  { key: 'overview', label: '总览', href: '/' },
  { key: 'products', label: '商品档案', href: '/pages/商品档案.html' },
  { key: 'tiktok-shop', label: 'TikTok商城', href: 'https://shop.tiktok.com/us', ext: true },
  { key: 'sourcing', label: '1688 选品台', href: '/pages/货源接入.html' },
  { key: 'listing-queue', label: '产品发布队列', href: '/pages/产品发布队列.html' },
  { key: 'tiktok-collect', label: 'TikTok 采集 · 素材', href: '/pages/TikTok采集台.html' },
  { key: 'instagram', label: 'ins 采集 · 素材', href: '/pages/Instagram参考库.html' },
  { key: 'meitu', label: '美图工作室', href: '/pages/美图工作室.html' },
  { key: 'publish', label: '发布工作台', href: '/pages/发布工作台.html' },
  { key: 'tasks', label: '任务中心', href: '/pages/任务中心.html' },
  { key: 'system', label: '系统', href: '/pages/系统.html' },
];

const ICONS = {
  overview: '<path d="M4 13h6V4H4v9Zm0 7h6v-5H4v5Zm10 0h6v-9h-6v9Zm0-16v5h6V4h-6Z"/>',
  products: '<path d="M4 8l8-4 8 4-8 4-8-4Z"/><path d="M4 8v9l8 4 8-4V8M12 12v9"/>',
  'tiktok-shop': '<path d="M4 9h16"/><path d="M5 9v10h14V9"/><path d="M9 19v-5h6v5"/><path d="M4 9 6 4h12l2 5"/><path d="M8 9a2 2 0 0 0 4 0 2 2 0 0 0 4 0 2 2 0 0 0 4 0"/>',
  sourcing: '<path d="M4 7h16v13H4z"/><path d="M4 7 12 3l8 4"/><path d="M9 12h6M12 9v6"/>',
  selection: '<path d="M4 4h16v16H4z"/><path d="M8 15l3-3 2 2 4-5"/><path d="M8 8h2M8 11h2"/>',
  'listing-queue': '<path d="M4 5h16v14H4z"/><path d="M8 9h8M8 13h8M8 17h5"/>',
  'tiktok-collect': '<path d="M6 4h12v16H6z"/><path d="m9 9 5-2v6a2.5 2.5 0 1 1-2-2.4"/>',
  'video-library': '<path d="M4 5h16v14H4z"/><path d="M8 5v14M4 9h4"/><path d="m12 10 4 2.5-4 2.5v-5Z"/>',
  instagram: '<rect x="4" y="4" width="16" height="16" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r="1"/>',
  'ins-library': '<path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"/>',
  'image-studio': '<path d="M4 5h16v14H4z"/><path d="m5 17 4-4 3 3 2-2 5 5"/><path d="M8 9h.01"/>',
  meitu: '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>',
  video: '<path d="M4 5h16v14H4z"/><path d="M4 9h16M9 9v10M4 14h5"/><circle cx="16" cy="12" r="2"/>',
  publish: '<path d="M4 5h16v14H4z"/><path d="m9 9 6 3-6 3V9Z"/><path d="M8 20v1M16 20v1"/>',
  tasks: '<path d="M5 4h14v16H5z"/><path d="m8 10 2 2 4-4M8 16h8"/>',
  system: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2"/>',
};

const RAIL_GROUPS = [
  {
    label: '今天',
    items: [{ key: 'overview', label: '运营总览', href: '/' }],
  },
  {
    label: '选品与档案',
    items: [
      { key: 'products', label: '商品档案', href: '/pages/商品档案.html' },
      { key: 'tiktok-shop', label: 'TikTok商城', href: 'https://shop.tiktok.com/us', ext: true },
      { key: 'sourcing', label: '1688 选品台', href: '/pages/货源接入.html' },
      { key: 'selection', label: '选品定价', href: '/pages/选品台.html?ws=g2demo' },
      { key: 'listing-queue', label: '产品发布队列', href: '/pages/产品发布队列.html' },
      { key: 'listing', label: '上架编辑', href: '/pages/上架台.html' },
    ],
  },
  {
    label: '素材与学习',
    items: [
      { key: 'instagram', label: 'ins 采集 · 素材', href: '/pages/Instagram参考库.html' },
      { key: 'tiktok-collect', label: 'TikTok 采集 · 素材', href: '/pages/TikTok采集台.html' },
    ],
  },
  {
    label: '内容生产',
    items: [
      { key: 'meitu', label: '美图工作室', href: '/pages/美图工作室.html' },
    ],
  },
  {
    label: '发布与复盘',
    items: [
      { key: 'publish', label: '发布工作台', href: '/pages/发布工作台.html' },
      { key: 'tasks', label: '任务中心', href: '/pages/任务中心.html' },
      { key: 'finance', label: '资金台账', href: '/pages/资金台账.html' },
      { key: 'insight', label: '经营日报', href: '/pages/经营日报.html' },
    ],
  },
  {
    label: '系统',
    items: [
      { key: 'system', label: '连接器与系统', href: '/pages/系统.html' },
      { key: 'model', label: '模型台', href: '/pages/模型台.html' },
    ],
  },
];

function el(tag, attrs = {}, html = '') {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') node.className = v;
    else if (k === 'dataset') Object.assign(node.dataset, v);
    else node.setAttribute(k, v);
  }
  if (html) node.innerHTML = html;
  return node;
}

/* 样式兜底：确保 v3.css 在页面 CSS 之后、premium.css 永远最后加载。
 * 页面若已手写 <link>，这里不重复插入；缺的按顺序补齐（含 25 个二级页）。 */
function ensureStyles() {
  const links = [...document.querySelectorAll('link[rel="stylesheet"]')];
  const hasV3 = links.some((l) => (l.getAttribute('href') || '').includes('v3.css'));
  const hasPremium = links.some((l) => (l.getAttribute('href') || '').includes('premium.css'));

  if (!hasV3) {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = '/v3.css';
    link.dataset.v3Css = '1';
    const premium = links.find((l) => (l.getAttribute('href') || '').includes('premium.css'));
    if (premium) premium.parentNode.insertBefore(link, premium);
    else document.head.appendChild(link);
  }

  if (!hasPremium) {
    const link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = '/premium.css';
    link.dataset.premiumCss = '1';
    document.head.appendChild(link);
  }
}

function toast(message, kind = '') {
  let root = document.querySelector('.toast-root');
  if (!root) {
    root = el('div', { class: 'toast-root' });
    document.body.appendChild(root);
  }
  const node = el('div', { class: `toast ${kind}` });
  node.textContent = message;
  root.appendChild(node);
  setTimeout(() => node.remove(), 3200);
}

function buildItem(item, active) {
  const node = el('a', {
    class: `item${item.key === active ? ' active' : ''}${item.soon ? ' soon' : ''}${item.ext ? ' ext' : ''}`,
    href: item.href,
  });
  node.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[item.key] || ''}</svg><span>${item.label}</span>`;
  if (item.ext) {
    /* 外部站点：新窗口打开，不占本机导航栈 */
    node.setAttribute('target', '_blank');
    node.setAttribute('rel', 'noopener noreferrer');
    node.title = `${item.label}（外部站点，新窗口打开）`;
  }
  if (item.soon) {
    node.addEventListener('click', (ev) => {
      ev.preventDefault();
      toast(`「${item.label}」待补：接口已留，页面尚未开放。`);
    });
  }
  return node;
}

/* 窄屏折叠：把右侧放不下的页签收进「更多」下拉。顶栏不横向滚动、不裁字。 */
function setupOverflow(bar, items, activeKey) {
  const wrap = el('div', { class: 'nav-more-wrap' });
  wrap.innerHTML = `
    <button class="nav-more" type="button" aria-haspopup="true" aria-expanded="false">
      <span>更多</span>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
    </button>
    <div class="nav-more-menu" role="menu"></div>`;
  const btn = wrap.querySelector('.nav-more');
  const menu = wrap.querySelector('.nav-more-menu');
  items.appendChild(wrap);

  const toggle = (force) => {
    const open = force === undefined ? !wrap.classList.contains('open') : force;
    if (open) {
      const rect = btn.getBoundingClientRect();
      menu.style.top = `${Math.round(rect.bottom + 8)}px`;
      menu.style.right = `${Math.round(window.innerWidth - rect.right)}px`;
    }
    wrap.classList.toggle('open', open);
    btn.setAttribute('aria-expanded', String(open));
  };
  btn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    toggle();
  });
  document.addEventListener('click', (ev) => {
    if (!wrap.contains(ev.target)) toggle(false);
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') toggle(false);
  });

  const layout = () => {
    const links = Array.from(items.querySelectorAll(':scope > .item'));
    links.forEach((n) => { n.style.display = ''; });
    menu.innerHTML = '';
    wrap.style.display = 'none';
    toggle(false);
    items.style.overflowX = 'hidden';

    const avail = items.clientWidth;
    if (!avail || !links.length) return;

    const origin = items.getBoundingClientRect().left;
    const rightOf = (n) => n.getBoundingClientRect().right - origin;
    if (rightOf(links[links.length - 1]) <= avail - 2) {
      btn.classList.remove('active');
      return;
    }

    wrap.style.display = 'inline-flex';
    const limit = avail - wrap.getBoundingClientRect().width - 4;
    const hidden = [];
    for (const n of links) {
      if (rightOf(n) > limit) {
        n.style.display = 'none';
        hidden.push(n);
      }
    }
    if (!hidden.length) {
      wrap.style.display = 'none';
      return;
    }

    const activeHidden = hidden.some((n) => n.classList.contains('active'));
    btn.classList.toggle('active', activeHidden);
    for (const n of hidden) {
      const link = el('a', { href: n.getAttribute('href'), role: 'menuitem' }, n.textContent.trim());
      link.className = n.classList.contains('active') ? 'active' : '';
      if (n.getAttribute('target')) {
        link.setAttribute('target', n.getAttribute('target'));
        link.setAttribute('rel', n.getAttribute('rel') || 'noopener noreferrer');
      }
      menu.appendChild(link);
    }
  };

  layout();
  let timer = 0;
  window.addEventListener('resize', () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(layout, 120);
  });
  window.addEventListener('load', layout);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(layout).catch(() => {});
  return layout;
}

export function mountNav({ active = 'overview', mount = document.body } = {}) {
  if (document.querySelector('.topnav')) return;
  ensureStyles();
  const bar = el('header', { class: 'topnav', role: 'banner' });
  bar.innerHTML = `
    <a class="brand" href="/" aria-label="通用电商工作台">
      <svg viewBox="0 0 64 64" role="img" aria-hidden="true">
        <rect x="1.5" y="1.5" width="61" height="61" rx="12" fill="none" stroke="#3a352b" stroke-width="1.5"/>
        <rect x="12" y="12" width="17" height="17" rx="3" fill="#efe8db"/>
        <rect x="35" y="12" width="17" height="17" rx="3" fill="#7d7567"/>
        <rect x="12" y="35" width="17" height="17" rx="3" fill="none" stroke="#efe8db" stroke-width="2"/>
        <rect x="35" y="35" width="17" height="17" rx="3" fill="none" stroke="#7d7567" stroke-width="2"/>
      </svg>
      <span class="word"><span class="name">电商工作台</span><span class="sub">General Commerce</span></span>
    </a>
    <nav class="items" aria-label="主导航"></nav>
    <div class="actions">
      <span class="env-pill">LOCAL · ${location.port || "80"}</span>
      <span class="mock-badge" id="mock-badge" title="未配置模型 Key：返回结构一致，但不是真实调用">演示模式</span>
      <button class="nav-btn" id="nav-refresh" type="button">刷新</button>
    </div>`;

  const items = bar.querySelector('.items');
  for (const item of NAV_ITEMS) items.appendChild(buildItem(item, active));
  document.body.insertBefore(bar, document.body.firstChild);
  document.body.style.paddingTop = 'var(--nav-h, 60px)';
  bar.querySelector('#nav-refresh').addEventListener('click', () => location.reload());
  const relayout = setupOverflow(bar, items, active);

  refreshMockBadge().then(() => {
    relayout();
    requestAnimationFrame(relayout);
  });
  setTimeout(relayout, 360);
  return bar;
}

export async function refreshMockBadge() {
  const badge = document.querySelector('#mock-badge');
  if (!badge) return;
  try {
    const resp = await fetch('/health', { cache: 'no-store' });
    const body = await resp.json();
    const llm = body.llm || body.data?.llm || {};
    badge.classList.toggle('on', !!llm.mock);
    if (llm.mock) {
      badge.textContent = '演示模式';
      badge.title = '未配置模型 Key：返回结构一致，但不是真实调用';
    } else {
      badge.textContent = '真实通道';
      badge.title = '已配置模型通道';
      badge.style.color = 'var(--amber)';
    }
  } catch (err) {
    badge.classList.remove('on');
  }
}

export function mountRail({ active = '', mount = document.querySelector('#rail') } = {}) {
  if (!mount || mount.dataset.mounted === '1') return;
  mount.dataset.mounted = '1';
  mount.classList.add('rail');
  const frag = document.createDocumentFragment();
  for (const group of RAIL_GROUPS) {
    const wrap = el('div', { class: 'rail-group' });
    wrap.appendChild(el('p', { class: 'rail-label' }, group.label));
    for (const item of group.items) {
      const link = el('a', {
        class: `rail-item${item.key === active ? ' active' : ''}`,
        href: item.href,
      }, `<span>${item.label}</span>`);
      if (item.ext) {
        link.setAttribute('target', '_blank');
        link.setAttribute('rel', 'noopener noreferrer');
        link.title = `${item.label}（外部站点，新窗口打开）`;
        link.classList.add('ext');
      }
      wrap.appendChild(link);
    }
    frag.appendChild(wrap);
  }
  mount.innerHTML = '';
  mount.appendChild(frag);
}

function autoMount() {
  const active = document.body.dataset.navActive || 'overview';
  mountNav({ active });
  mountRail({ active: document.body.dataset.railActive || active });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', autoMount);
} else {
  autoMount();
}
