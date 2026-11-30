/* 美图工作室：图片生产 + 视频创作合并页。
   版式参照美图设计室的公开界面结构；数据全部走本工作台 m5/m6 真实接口，
   未接入的能力标记「待补」或跳转 DesignKit，不伪造生成结果。 */

const WS = localStorage.getItem('wb_workspace') || 'demo';
const viewEl = document.getElementById('view-work');
const viewDkEl = document.getElementById('view-designkit');
let dkAutoTimer = null;

/* ---------------- 基础工具 ---------------- */
const qs = (sel, root = document) => root.querySelector(sel);
const qsa = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(value) {
  return String(value == null ? '—' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function toast(message, kind = '') {
  const root = document.getElementById('dk-toasts');
  const node = document.createElement('div');
  node.className = `dk-toast ${kind}`;
  node.textContent = message;
  root.appendChild(node);
  setTimeout(() => node.remove(), 4200);
}

async function parse(resp) {
  let json = null;
  try { json = await resp.json(); } catch { json = null; }
  if (!resp.ok || !json || json.ok === false) {
    const err = (json && json.error) || {};
    const e = new Error(err.message || `HTTP ${resp.status}`);
    e.code = err.code; e.hint = err.hint; e.detail = err.detail;
    throw e;
  }
  return json.data;
}

async function m5(path, options = {}) {
  const headers = { Accept: 'application/json', 'X-Workspace-Id': WS, ...(options.headers || {}) };
  let body = options.body;
  if (body && typeof body !== 'string' && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  return parse(await fetch(path.startsWith('/api/') ? path : `/api/v1/m5${path}`, {
    cache: 'no-store', ...options, headers, body,
  }));
}

async function m6(path, options = {}) {
  const headers = { Accept: 'application/json', 'X-Workspace-Id': WS, ...(options.headers || {}) };
  let body = options.body;
  if (body && typeof body !== 'string' && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  return parse(await fetch(`/api/v1/m6${path}`, { cache: 'no-store', ...options, headers, body }));
}

/* ---------------- 图标 ---------------- */
const ICONS = {
  home: '<path d="M4 11 12 4l8 7"/><path d="M6 10v10h12V10"/>',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>',
  layers: '<path d="M12 3 3 8l9 5 9-5-9-5Z"/><path d="m3 13 9 5 9-5"/><path d="m3 18 9 5 9-5"/>',
  copy: '<rect x="7" y="4" width="13" height="13" rx="2"/><path d="M4 8v11a2 2 0 0 0 2 2h11"/>',
  social: '<path d="M4 5h16v14H4z"/><path d="m5 17 4-4 3 3 2-2 5 5"/><circle cx="9" cy="9" r="1.3"/>',
  shirt: '<path d="M8 4 4 7l2 4 2-1v10h8V10l2 1 2-4-4-3"/>',
  video: '<rect x="3" y="5" width="13" height="14" rx="2"/><path d="m16 9 5-2v10l-5-2"/>',
  image: '<rect x="4" y="5" width="16" height="14" rx="2"/><circle cx="9" cy="10" r="1.4"/><path d="m5 17 4-4 3 3 3-3 4 4"/>',
  cutout: '<path d="M4 8V5h3M17 5h3v3M20 16v3h-3M7 19H4v-3"/><path d="m9 12 2 2 4-5"/>',
  clarity: '<circle cx="11" cy="11" r="6"/><path d="m16 16 4 4"/><path d="M9 11h4M11 9v4"/>',
  expand: '<rect x="8" y="8" width="8" height="8"/><path d="M4 9V4h5M20 15v5h-5"/>',
  film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
  rotate: '<path d="M20 12a8 8 0 1 1-3-6"/><path d="M20 4v5h-5"/>',
  assets: '<path d="M4 7h6l2 2h8v9H4V7Z"/><path d="M4 7V5h6l2 2"/>',
  more: '<circle cx="6" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="18" cy="12" r="1"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2 2M16 16l2 2M18 6l-2 2M8 16l-2 2"/>',
  send: '<path d="M4 12 20 4l-4 16-4-6-8-2Z"/>',
  download: '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 21h16"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v5h-5"/>',
  external: '<path d="M14 4h6v6"/><path d="m20 4-9 9"/><path d="M19 14v6H4V5h6"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 2"/>',
  user: '<circle cx="12" cy="8" r="3"/><path d="M5 20c1.5-4 4-6 7-6s5.5 2 7 6"/>',
};

function icon(name, cls = '') {
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ICONS.image}</svg>`;
}

/* ---------------- 工具与页面配置 ---------------- */
const KIT_MODULES = [
  ['hero', '首屏主视觉', '传递核心价值'],
  ['selling', '核心卖点图', '突出差异优势'],
  ['scene', '使用场景图', '呈现真实使用'],
  ['angle', '多角度图', '多角度呈现外观'],
  ['mood', '场景氛围图', '建立生活联想'],
  ['detail', '商品细节图', '放大材质工艺'],
  ['brand', '品牌故事图', '讲清来路与信任'],
  ['size', '尺寸容量图', '降低决策疑问'],
];
const DETAIL_MODULES = [
  ['hero', '首屏主视觉', '第一屏定调'],
  ['selling', '核心卖点', '3–5 条硬指标'],
  ['scene', '场景模块', '真实使用画面'],
  ['compare', '对比说明', '前后/同类差异'],
  ['detail', '细节材质', '微距与工艺'],
  ['spec', '参数规格', '尺寸容量承重'],
  ['package', '包装清单', '到手包含什么'],
  ['service', '售后说明', '退换与质保'],
];
const CLONE_MODULES = [
  ['layout', '版式结构', '拆解参考排版'],
  ['hook', '首图钩子', '复用注意力结构'],
  ['palette', '配色关系', '只借色彩关系'],
  ['rhythm', '信息节奏', '图间阅读顺序'],
  ['scene', '场景类型', '同类型场景'],
  ['cta', '收尾引导', '最后一张促单'],
];
const SOCIAL_MODULES = [
  ['cover', '封面主图', '4:5 信息流封面'],
  ['point', '卖点内页', '一条一个理由'],
  ['scene', '种草图', '生活化使用'],
  ['cta', '行动收尾', '评论/点击引导'],
];

const TOOLS = {
  'product-kit': {
    name: '商品套图', desc: '上传商品原图，生成一套能直接上架的商品图', cover: 'cover-1', icon: 'grid',
    ratio: '1:1', modules: KIT_MODULES, hot: true, stage: '已接入',
    note: '模块会写进提示词；现有生成链路每个底图产出 1 张，2–3 张底图起批。',
  },
  'detail-page': {
    name: 'A+ / 详情页', desc: '按模块拆详情页，先出首屏与卖点，再补参数与场景', cover: 'cover-2', icon: 'layers',
    ratio: '16:9', modules: DETAIL_MODULES, hot: true, stage: '已接入',
    note: '详情页按模块描述生成，逐张 QA；平台规范以目标平台上架要求为准。',
  },
  'clone': {
    name: '爆款图复刻', desc: '只拆参考图的结构与节奏，画面必须重新生成', cover: 'cover-4', icon: 'copy',
    ratio: '1:1', modules: CLONE_MODULES, stage: '已接入',
    note: '参考原图不得直接发布；只借结构、配色关系和阅读顺序，复用像素会被闸门拦。',
  },
  'social-kit': {
    name: '带货图文', desc: '封面 + 内页的社媒种草图文，适合 4:5 信息流', cover: 'cover-5', icon: 'social',
    ratio: '4:5', modules: SOCIAL_MODULES, stage: '已接入',
    note: '图文按 4:5 输出；文案与图片分开放，避免把没有的卖点写进图里。',
  },
};

const EXTERNAL_TOOLS = [
  { key: 'white-bg', name: '白底精修', desc: '抠图换纯白底，符合主流平台主图规格', cover: 'cover-3', icon: 'cutout', route: 'designkit-new', preset: 'white-bg', stage: 'DesignKit 任务' },
  { key: 'cutout', name: '智能抠图', desc: '一键去背景，透明底或白底导出', cover: 'cover-6', icon: 'cutout', route: 'designkit-new', preset: 'cutout', stage: 'DesignKit 任务' },
  { key: 'clarity', name: '变清晰', desc: '画质修复与锐化，救回模糊原图', cover: 'cover-7', icon: 'clarity', route: 'designkit-new', preset: 'clarity', stage: 'DesignKit 任务' },
  { key: 'expand', name: 'AI 扩图', desc: '延展画布，适配不同平台尺寸', cover: 'cover-8', icon: 'expand', route: 'designkit-new', preset: 'expand', stage: 'DesignKit 任务' },
];

const VIDEO_TOOLS = [
  { key: 'video-daihuo', name: '带货短视频', desc: '钩子 + 演示 + 卖点 + CTA，走八段生产状态机', cover: 'cover-2', icon: 'video', route: 'video', stage: '已接入', hot: true },
  { key: 'video-clone', name: '爆款视频复刻', desc: '拆参考视频结构，重写口播与分镜后再拍', cover: 'cover-4', icon: 'film', route: 'video', stage: '已接入' },
  { key: 'video-product', name: '产品特写视频', desc: '细节、材质、使用动作的近景展示', cover: 'cover-1', icon: 'film', route: 'video', stage: '已接入' },
  { key: 'video-360', name: '360° 旋转视频', desc: '环绕展示外观，需要实拍或 3D 素材', cover: 'cover-8', icon: 'rotate', stage: '待补' },
  { key: 'video-story', name: '剧情广告', desc: '网感剧情脚本与分镜，按需外发制作', cover: 'cover-5', icon: 'film', stage: '待补' },
];

const DK_PRESETS = {
  'product-kit': { label: '商品套图', icon: 'grid', prompt: '为商品{product}生成一套 TikTok 商品套图：主图、卖点图、场景图、细节图，英文文案，1:1。商品外观以上传图为准，不改结构，不编造参数。' },
  'white-bg': { label: '白底精修', icon: 'cutout', prompt: '把上传的商品图换成纯白底，保留商品主体与真实比例，输出适合电商主图的 1:1 图片；不改变颜色、材质与结构。' },
  'cutout': { label: '智能抠图', icon: 'cutout', prompt: '把上传的商品图做智能抠图，输出透明底 PNG；主体边缘干净，不改变商品颜色与结构。' },
  'clarity': { label: '变清晰', icon: 'clarity', prompt: '修复上传图片的清晰度，去噪但不要过度锐化，不改变商品结构与颜色。' },
  'expand': { label: 'AI 扩图', icon: 'expand', prompt: '把上传图片扩图到 4:5，延展背景但不要改变商品主体结构；输出适合社媒的商品图。' },
  'video': { label: '带货视频', icon: 'video', prompt: '基于商品图和真实卖点，生成一条 9:16 TikTok 带货短视频：前三秒钩子、使用演示、核心卖点、CTA；不编造未验证的证言。' },
};

const RAIL = [
  { key: 'home', label: '首页', icon: 'home' },
  { key: 'designkit', label: '设计任务', icon: 'spark' },
  { key: 'product-kit', label: '商品套图', icon: 'grid' },
  { key: 'detail-page', label: 'A+详情', icon: 'layers' },
  { key: 'clone', label: '爆款复刻', icon: 'copy' },
  { key: 'social-kit', label: '带货图文', icon: 'social' },
  { key: 'sep' },
  { key: 'video', label: '视频创作', icon: 'video' },
  { key: 'image-tools', label: '图像处理', icon: 'cutout' },
  { key: 'assets', label: '资产库', icon: 'assets' },
];

/* ---------------- 状态 ---------------- */
const S = {
  route: 'home', tool: null, products: [], accounts: [], productId: null, account: '',
  context: null, bases: [], refs: [], selected: new Set(), selectedAssets: new Set(),
  tab: 'assets', modules: new Set(), settings: { platform: 'TikTok', language: '英文', style: '棚拍', ratio: '1:1' },
  note: '', assets: [], sets: [], qaAssetId: null, mock: true, busy: false,
  homeCategory: '全部', search: '',
  promptDraft: '',
  video: { status: {}, list: [], detail: null, stage: '', focus: true, brief: null },
  showMock: false, productSearch: '',
  brief: null, syncedNote: '', syncAt: '', syncing: false,
  picker: { open: false, target: '', q: '', items: [], loading: false, error: '' },
  dk: { status: null, rooms: [], detail: null, mode: 'rooms', selected: null, preset: null, busy: false, error: '', files: [], uploads: [], loading: false, draft: '', autoDraft: '', dkProduct: null, productQuery: '', confirmation: false, urlsText: '', replyUploads: [], replyUrlsText: '', replyDraft: '', pptxFiles: [], busyPptx: false, auto: false },
};

const STATUS_LABEL = {
  source: '源素材', draft: '草稿', qa_pending: '待 QA', qa_passed: 'QA 已过', qa_failed: 'QA 未过',
  ready: '可交付', published: '已发布', archived: '已归档', done: '完成', partial: '部分成功',
  failed: '失败', queued: '排队', running: '运行中', new: '新样本', valid: '校验通过',
};
const statusClass = (s) => (['qa_passed', 'ready', 'published', 'done', 'valid'].includes(s) ? 'ok'
  : ['failed', 'qa_failed'].includes(s) ? 'todo' : '');
const tag = (s) => `<span class="dk-tag ${statusClass(s)}">${esc(STATUS_LABEL[s] || s || '—')}</span>`;

function mediaBox(src, alt, cls = '') {
  if (!src) return `<div class="noimg">未落本地图</div>`;
  return `<img src="${esc(src)}" alt="${esc(alt || '')}" loading="lazy" decoding="async" data-zoom="${esc(src)}" class="${cls}">`;
}

/* ---------------- 路由 ---------------- */
function routeOf() {
  return (location.hash || '#home').replace(/^#/, '') || 'home';
}

function go(route) {
  if (routeOf() === route) applyRoute();
  else location.hash = `#${route}`;
}

function applyRoute() {
  const route = routeOf();
  S.route = route;
  renderRail();
  ['home', 'designkit', 'work', 'assets', 'image-tools'].forEach((key) => {
    qs(`#view-${key}`).hidden = true;
  });
  const name = qs('#dk-tool-name');
  if (route === 'home') {
    qs('#view-home').hidden = false;
    name.textContent = '首页';
    renderHome();
    return;
  }
  if (route === 'designkit' || route === 'designkit-new') {
    qs('#view-designkit').hidden = false;
    name.textContent = '设计任务';
    if (route === 'designkit-new') S.dk.mode = 'new';
    else if (S.dk.mode !== 'detail') S.dk.mode = 'rooms';
    openDesignKit();
    return;
  }
  if (route === 'assets') {
    qs('#view-assets').hidden = false;
    name.textContent = '资产库';
    openAssets();
    return;
  }
  if (route === 'image-tools') {
    qs('#view-image-tools').hidden = false;
    name.textContent = '图像处理';
    renderImageTools();
    return;
  }
  if (route === 'video') {
    qs('#view-work').hidden = false;
    name.textContent = '视频创作';
    openVideo();
    return;
  }
  const tool = TOOLS[route];
  if (!tool) { go('home'); return; }
  qs('#view-work').hidden = false;
  name.textContent = tool.name;
  openTool(route);
}

function renderRail() {
  const rail = document.getElementById('dk-rail');
  rail.innerHTML = RAIL.map((item) => {
    if (item.key === 'sep') return '<div class="dk-rail-sep"></div>';
    const active = S.route === item.key
      || (S.route === 'designkit-new' && item.key === 'designkit')
      || (S.route === 'video' && item.key === 'video');
    const ready = item.key === 'designkit' && S.dk.status && S.dk.status.connected;
    return `<button class="dk-rail-item ${active ? 'active' : ''}" data-route="${item.key}" type="button">
      ${icon(item.icon)}<span>${esc(item.label)}${item.key === 'designkit' ? `<i class="dk-rail-dot ${ready ? 'ok' : ''}"></i>` : ''}</span>
    </button>`;
  }).join('');
}

/* ---------------- 首页 ---------------- */
function toolCard(item) {
  const status = item.stage || '';
  const badgeClass = status === '已接入' ? 'ok' : /DesignKit/.test(status) ? 'ext' : 'todo';
  const route = item.route || '';
  return `<button class="dk-card" data-tool="${esc(item.key)}" data-route="${esc(route)}" data-preset="${esc(item.preset || '')}" data-url="${esc(item.url || '')}" data-stage="${esc(status)}" type="button">
    <div class="dk-cover ${esc(item.cover)}">
      ${item.hot ? '<span class="hot">热门</span>' : ''}
      <span class="sheet"></span>
      <span class="big-icon">${icon(item.icon)}</span>
    </div>
    <div class="dk-card-body">
      <h3>${esc(item.name)} <span class="dk-tag ${badgeClass}">${esc(status)}</span></h3>
      <p>${esc(item.desc)}</p>
    </div>
  </button>`;
}

function allTools() {
  return [
    ...Object.entries(TOOLS).map(([key, t]) => ({ ...t, key, route: key, category: '电商设计' })),
    ...VIDEO_TOOLS.map((t) => ({ ...t, category: '视频创作' })),
    ...EXTERNAL_TOOLS.map((t) => ({ ...t, category: '图像处理' })),
  ];
}

function homePickHTML() {
  const p = currentProduct();
  const brief = currentBrief(p);
  return `<div class="dk-home-pick">
    <span class="dk-step-no">01</span><b>选商品</b>
    ${p ? `<span class="cur"><i>#${esc(p.id)}</i>${esc(_short(p.title, 52))}</span>` : '<span class="cur muted">未选 · 先去商品档案挑一个</span>'}
    ${brief ? `<span class="dk-tag ok">已同步 · ${esc(brief.counts.images)} 图 / ${esc(brief.counts.selling_points)} 卖点</span>` : ''}
    <span class="spacer"></span>
    <button class="dk-tiny" data-pick-product="home" type="button">从商品档案选择</button>
    ${p ? `<button class="dk-tiny primary" data-sync-product="${esc(p.id)}" data-sync-target="home" type="button">${brief ? '重新同步' : '一键同步'}</button>` : ''}
  </div>`;
}

function renderHome() {
  const cats = ['全部', '电商设计', '视频创作', '图像处理'];
  const typedPrompt = (qs('#dk-prompt-input') && qs('#dk-prompt-input').value) || S.promptDraft || '';
  S.promptDraft = typedPrompt;
  const quick = [
    { key: 'product-kit', route: 'product-kit', label: '商品套图', icon: 'grid', color: '#2f6bff' },
    { key: 'designkit', route: 'designkit', label: '设计任务', icon: 'spark', color: '#7159e8' },
    { key: 'white-bg', route: 'designkit-new', preset: 'white-bg', label: '白底精修', icon: 'cutout', color: '#e07a2f' },
    { key: 'video', route: 'video', label: '带货短视频', icon: 'video', color: '#7159e8' },
    { key: 'clone', route: 'clone', label: '爆款复刻', icon: 'copy', color: '#c8952f' },
    { key: 'image-tools', route: 'image-tools', label: '图像处理', icon: 'image', color: '#2a93b5' },
    { key: 'social-kit', route: 'social-kit', label: '带货图文', icon: 'social', color: '#c25a76' },
    { key: 'all', route: '', label: '全部工具', icon: 'more', color: '#6b7280', action: 'all' },
  ];
  const el = document.getElementById('view-home');
  el.innerHTML = `<div class="dk-home">
    <div class="dk-hero">
      <h1>让商品图与短视频，好看又能卖</h1>
      <p>图片生产与视频创作合并成一条线：先出图，再过 QA，再进图组；视频走八段状态机，回传才放行。</p>
    </div>
    <div class="dk-prompt">
      <textarea id="dk-prompt-input" placeholder="请输入你的设计需求，例如：给这款户外收纳箱出一套 TikTok 主图，英文，4:5">${esc(typedPrompt)}</textarea>
      <div class="dk-prompt-foot">
        <button class="dk-chip" data-quick="product-kit" type="button">${icon('grid')} 商品套图</button>
        <button class="dk-chip" data-quick="designkit-new" type="button">${icon('spark')} 设计任务</button>
        <button class="dk-chip" data-quick="image-tools" type="button">${icon('image')} 图像处理</button>
        <span class="dk-chip" style="cursor:default">1:1 / 4:5 / 16:9</span>
        <span class="dk-chip" style="cursor:default">AI 生成必须披露</span>
        <button class="dk-send" id="dk-prompt-send" type="button" aria-label="发送">${icon('send')}</button>
      </div>
    </div>
    ${homePickHTML()}
    <div class="dk-quick">
      ${quick.map((q) => `<button data-route="${esc(q.route)}" data-preset="${esc(q.preset || '')}" data-url="${esc(q.url || '')}" data-action="${esc(q.action || '')}" type="button">
        <span class="qi" style="color:${q.color}">${icon(q.icon)}</span><b>${esc(q.label)}</b>
      </button>`).join('')}
    </div>
    <div class="dk-recent" id="dk-recent"></div>
    <div class="dk-home-tabs">
      ${cats.map((c) => `<button class="dk-tab ${S.homeCategory === c ? 'active' : ''}" data-cat="${esc(c)}" type="button">${esc(c)}</button>`).join('')}
      <label class="dk-search">${icon('clarity')}<input id="dk-search-input" value="${esc(S.search)}" placeholder="搜索工具" /></label>
    </div>
    <div class="dk-grid" id="dk-grid"></div>
  </div>`;
  renderHomeGrid();
  renderHomeRecent();
  qs('#dk-search-input').addEventListener('input', (ev) => {
    S.search = ev.target.value.trim();
    renderHomeGrid();
  });
  qs('#dk-prompt-input').addEventListener('input', (ev) => {
    S.promptDraft = ev.target.value;
  });
}

function renderHomeGrid() {
  const grid = document.getElementById('dk-grid');
  if (!grid) return;
  const list = allTools().filter((t) => {
    if (S.homeCategory !== '全部' && t.category !== S.homeCategory) return false;
    if (S.search && !`${t.name}${t.desc}`.toLowerCase().includes(S.search.toLowerCase())) return false;
    return true;
  });
  grid.innerHTML = list.length ? list.map(toolCard).join('') : '<div class="dk-empty" style="grid-column:1/-1">没有匹配的工具。换个关键词，或回「全部」。</div>';
}

function renderHomeRecent() {
  const root = document.getElementById('dk-recent');
  if (!root) return;
  const rooms = S.dk.rooms || [];
  if (!S.dk.status || !S.dk.status.connected || !rooms.length) {
    root.hidden = true;
    root.innerHTML = '';
    return;
  }
  root.hidden = false;
  root.innerHTML = `<span class="dk-recent-label">${icon('clock')} DesignKit 最近任务</span>
    ${rooms.slice(0, 3).map((room) => `<button class="dk-recent-item" data-dk-room-preview="${esc(room.room_id)}" type="button">
      <span class="thumb">${room.cover ? `<img src="${esc(room.cover)}" alt="" loading="lazy" />` : icon('spark')}</span>
      <b>${esc(room.title)}</b><small>${esc(room.status === 'waiting' ? '待回复' : room.status === 'has_artifacts' ? `最近 ${room.output_count} 张` : '查看')}</small>
    </button>`).join('')}
    <a class="dk-link" href="#designkit">全部任务</a>`;
}

/* ---------------- 工作室上下文 ---------------- */
async function loadContext({ keep = false } = {}) {
  const params = new URLSearchParams();
  if (S.productId) params.set('product_id', S.productId);
  if (S.account) params.set('account', S.account);
  const data = await m5(`/studio/context?${params}`);
  S.context = data;
  S.products = data.products || [];
  S.accounts = data.accounts || [];
  S.productId = data.product ? data.product.id : null;
  S.account = data.account_handle || '';
  S.bases = data.bases || [];
  S.refs = data.reference_bases || [];
  S.sets = data.sets || [];
  if (!keep) S.selected.clear();
  const usable = new Set([...S.bases, ...S.refs].filter((b) => b.selectable).map((b) => b.base_key));
  S.selected = new Set([...S.selected].filter((k) => usable.has(k)));
  await loadAssets();
}

async function loadAssets() {
  if (!S.productId) { S.assets = []; return; }
  const data = await m5(`/assets?product_id=${encodeURIComponent(S.productId)}`);
  S.assets = data.assets || [];
}

async function ensureProducts() {
  if (S.products.length) return;
  const data = await m5('/studio/context');
  S.products = data.products || [];
  S.accounts = data.accounts || [];
}

/* ---------------- 选品与一键同步 ---------------- */
const PRODUCT_STATUS = {
  draft: '草稿', enriched: '已补全', ready: '可上架', locked: '已锁定',
  listed: '已上架', rejected: '已驳回', archived: '已归档',
};

function productStateLabel(p) {
  return (p && (p.status_label || PRODUCT_STATUS[p.status])) || (p && p.status) || '—';
}

function currentProduct() {
  if (S.context && S.context.product && String(S.context.product.id) === String(S.productId)) return S.context.product;
  return S.products.find((p) => String(p.id) === String(S.productId)) || null;
}

function currentBrief(p) {
  return S.brief && p && Number(S.brief.product_id) === Number(p.id) ? S.brief : null;
}

function clearSyncedNote() {
  if (S.syncedNote && S.note && S.note.includes(S.syncedNote)) {
    S.note = S.note.replace(S.syncedNote, '').trim();
  }
  S.syncedNote = '';
  S.syncAt = null;
  S.brief = null;
  const el = qs('#dk-note');
  if (el && el.value !== S.note) el.value = S.note;
}

function clearVideoBrief() {
  const old = S.video.brief || {};
  [['#vid-audience', 'audience'], ['#vid-scene', 'scene'], ['#vid-selling', 'selling_point']].forEach(([sel, key]) => {
    const el = qs(sel);
    if (!el) return;
    const oldValue = String(old[key] || '').trim();
    if (!el.value.trim() || (oldValue && el.value.trim() === oldValue)) el.value = '';
  });
  S.video.brief = null;
}

function productCover(p, brief) {
  if (brief) {
    const image = brief.images.find((i) => i.file_url);
    if (image) return image.file_url;
  }
  const base = S.bases.find((b) => baseSrc(b));
  if (base) return baseSrc(base);
  const listed = S.products.find((x) => String(x.id) === String(p && p.id));
  return (listed && listed.cover_url) || '';
}

function productStepHTML() {
  const p = currentProduct();
  if (!p) {
    return `<button class="dk-pick-empty" data-pick-product="1" type="button">
      <span class="plus">＋</span><b>从商品档案选择商品</b>
      <small>选完自动带入标题、参数、卖点与商品图</small>
    </button>`;
  }
  const brief = currentBrief(p);
  const cover = productCover(p, brief);
  const count = brief ? brief.counts.images : (S.products.find((x) => String(x.id) === String(p.id)) || {}).image_count;
  const missing = (brief ? brief.missing.map((m) => m.label) : (p.gaps || []).map((g) => g.label));
  return `<div class="dk-pick-current">
    <div class="ph">${cover ? `<img src="${esc(cover)}" alt="商品封面" loading="lazy" />` : '无图'}</div>
    <div class="info">
      <b>#${esc(p.id)} · ${esc(p.title)}</b>
      <small>${esc(productStateLabel(p))} · 完整度 ${esc(p.completeness)}%${count == null ? '' : ` · ${esc(count)} 张图`}${p.is_test ? ' · 演示商品' : ''}</small>
      ${missing.length ? `<div class="dk-pick-miss">缺 ${missing.length} 项：${esc(missing.slice(0, 5).join(' · '))}</div>` : '<div class="dk-pick-ok">核心字段齐全</div>'}
      <div class="dk-pick-sync">${brief ? `已同步 ${esc((S.syncAt || '').slice(11, 16))}` : '未同步：点「一键同步」'}</div>
    </div>
  </div>
  <div class="dk-pick-actions">
    <button class="dk-tiny" data-pick-product="1" type="button">从商品档案选择</button>
    <button class="dk-tiny primary" data-sync-product="${esc(p.id)}" type="button" ${S.syncing ? 'disabled' : ''}>${S.syncing ? '同步中…' : (brief ? '重新同步' : '一键同步')}</button>
  </div>`;
}

function syncReceiptHTML() {
  const p = currentProduct();
  const brief = currentBrief(p);
  if (!p) return '';
  if (!brief) {
    return `<div class="dk-panel-note warn">已选商品 #${esc(p.id)}，但还没同步档案。点商品卡或选品区的「一键同步」，把标题、参数、卖点与商品图一次带进来。</div>`;
  }
  const missing = brief.missing.map((m) => m.label);
  return `<div class="dk-sync-receipt">
    <span class="stamp">✔ 已同步</span>
    <b>#${esc(p.id)}</b>
    <span>${esc(brief.counts.facts)} 项事实 · ${esc(brief.counts.selling_points)} 条卖点素材 · ${esc(brief.counts.images)} 张商品图</span>
    ${missing.length ? `<span class="miss">缺 ${esc(missing.join('、'))}（未编造）</span>` : '<span class="ok">核心字段齐全</span>'}
    ${brief.readiness.warnings.length ? `<span class="dk-sync-warn">⚠ ${esc(brief.readiness.warnings.join('；'))}</span>` : ''}
    <span class="at">${esc((S.syncAt || '').replace('T', ' ').slice(0, 16))}</span>
  </div>`;
}

function composeNote(brief) {
  const lines = String(brief.prompt_block || '').split('\n');
  const body = lines.slice(1).join('\n');
  return `【商品档案 #${brief.product_id} · 一键同步】\n${body}\n以上为档案原文；没有的字段先回商品档案补，不在这里补写。`;
}

function composeDkPrompt(brief, presetKey) {
  const preset = DK_PRESETS[presetKey] || DK_PRESETS['product-kit'];
  const head = preset.prompt.replace('{product}', `「${brief.product.title}」`);
  return `${head}\n\n商品档案同步（原文照抄，禁止改写）：\n${brief.prompt_block}\n\n执行要求：缺失项不要编造；商品外观以上传图为准；不要生成前后对比或买家证言。`;
}

function videoBriefFrom(brief) {
  const points = (brief.selling_points || []).slice(0, 5).map((s) => s.text);
  const category = (brief.facts.find((f) => f.key === 'category_path') || {}).value || brief.product.category_id || 'home';
  return {
    audience: 'US TikTok shopper',
    scene: String(category).split('>').pop().trim() || 'home',
    selling_point: points.length ? `${points.join('; ')}. 只讲档案事实，缺参数就让观众看详情页` : 'show only product facts from the product file',
  };
}

function applyBrief(brief, target, keep = new Set()) {
  S.syncAt = brief.synced_at;
  const note = composeNote(brief);
  if (TOOLS[target] || target === 'home') {
    const prev = S.syncedNote;
    let cur = S.note || (qs('#dk-note') ? qs('#dk-note').value : '') || '';
    if (prev && cur.includes(prev)) cur = cur.replace(prev, note).trim();
    else cur = cur ? `${cur}\n\n${note}` : note;
    S.note = cur;
    S.syncedNote = note;
    const usableKeys = new Set([...S.bases, ...S.refs].filter((b) => b.selectable).map((b) => b.base_key));
    const kept = [...keep].filter((k) => usableKeys.has(k));
    S.selected = kept.length ? new Set(kept) : new Set(S.bases.filter((b) => b.selectable).slice(0, 3).map((b) => b.base_key));
    return { images: S.selected.size };
  }
  if (target === 'video') {
    const vb = videoBriefFrom(brief);
    S.video.brief = vb;
    const audienceEl = qs('#vid-audience');
    if (audienceEl && !audienceEl.value.trim()) audienceEl.value = vb.audience;
    const sceneEl = qs('#vid-scene');
    if (sceneEl && !sceneEl.value.trim()) sceneEl.value = vb.scene;
    const sellingEl = qs('#vid-selling');
    if (sellingEl && !sellingEl.value.trim()) sellingEl.value = vb.selling_point;
    return { images: 0 };
  }
  if (target === 'dk' || target === 'image-tools' || target === 'designkit' || target === 'designkit-new') {
    S.dk.dkProduct = Number(brief.product_id);
    const auto = composeDkPrompt(brief, S.dk.preset || 'product-kit');
    if (!S.dk.autoDraft || S.dk.draft === S.dk.autoDraft || !S.dk.draft.trim()) S.dk.draft = auto;
    S.dk.autoDraft = auto;
    return { images: 0 };
  }
  return { images: 0 };
}

async function syncProduct(id, target = S.route) {
  if (!id || S.syncing) return;
  const keepSelection = new Set(S.selected);
  const sameProduct = String(S.productId) === String(id);
  S.syncing = true;
  try {
    const brief = await m5('/studio/product_sync', { method: 'POST', body: { product_id: Number(id), target } });
    if (!sameProduct) { clearSyncedNote(); clearVideoBrief(); }
    S.brief = brief;
    S.productId = Number(brief.product_id);
    S.productSearch = '';
    S.selectedAssets.clear();
    if (target === 'video') S.video.brief = videoBriefFrom(brief);
    await loadContext();
    const applied = applyBrief(brief, target, sameProduct ? keepSelection : new Set());
    if (TOOLS[target] && applied.images < 2) toast(`已同步 #${brief.product_id}，但可用底图只有 ${applied.images} 张，先回档案补图`, 'warn');
    else toast(`已同步 #${brief.product_id}：${brief.counts.facts} 项事实 / ${brief.counts.selling_points} 条卖点 / ${brief.counts.images} 张图`, 'ok');
    if (target === 'dk' || target === 'image-tools') {
      const attached = await attachBriefImages(brief).catch(() => 0);
      if (attached) toast(`已加 ${attached} 张商品图到 DesignKit 附件（webp 自动转 PNG）`, 'ok');
    }
    S.syncing = false;
    rerenderRoute();
  } catch (err) {
    toast(`${err.message}${err.hint ? `（${err.hint}）` : ''}`, 'bad');
  } finally {
    S.syncing = false;
  }
}

function rerenderRoute() {
  const route = S.route;
  if (route === 'home') renderHome();
  else if (route === 'assets') openAssets();
  else if (route === 'image-tools') renderImageTools();
  else if (route === 'designkit' || route === 'designkit-new') renderDesignKit();
  else if (route === 'video') renderVideo();
  else if (TOOLS[route]) renderWork();
}

/* ---------------- 商品档案选品器 ---------------- */
function pickerFiltered() {
  const q = S.picker.q.trim().toLowerCase();
  return S.picker.items.filter((p) => !q || `#${p.id} ${p.title || ''} ${p.title_en || ''}`.toLowerCase().includes(q));
}

function pickerBodyHTML() {
  const list = pickerFiltered();
  if (S.picker.loading) return '<div class="dk-picker-empty">正在读取商品档案…</div>';
  if (S.picker.error) return `<div class="dk-picker-empty">读取失败：${esc(S.picker.error)}</div>`;
  if (!list.length) return '<div class="dk-picker-empty">没有匹配的商品。换个关键词，或先去商品档案建档。</div>';
  return `<div class="dk-picker-grid">${list.map((p) => `<button class="dk-pick-card" data-pick-id="${esc(p.id)}" type="button">
      <span class="pic">${p.cover_url ? `<img src="${esc(p.cover_url)}" alt="" loading="lazy" />` : '<i>无图</i>'}</span>
      <span class="txt">
        <b>#${esc(p.id)} · ${esc(p.title || '—')}</b>
        <small>${esc(productStateLabel(p))} · 完整度 ${esc(p.completeness)}% · ${esc(p.image_count)} 张图${p.is_test ? ' · 演示' : ''}</small>
      </span>
      <span class="go">选用</span>
    </button>`).join('')}</div>`;
}

function pickerHTML() {
  return `<div class="dk-picker-panel" role="dialog" aria-modal="true" aria-label="从商品档案选择商品">
    <div class="dk-picker-head">
      <div><h3>从商品档案选择</h3><p>选用后自动同步标题、事实、卖点与商品图；同步前不改档案。</p></div>
      <button class="dk-picker-x" data-picker-close="1" type="button" aria-label="关闭">×</button>
    </div>
    <div class="dk-picker-bar">
      <label>${icon('clarity')}<input id="dk-picker-q" value="${esc(S.picker.q)}" placeholder="搜索 #编号 / 商品名 / 英文标题" /></label>
      <span id="picker-count">${esc(pickerFiltered().length)} / ${esc(S.picker.items.length)} 个商品 · 只列未归档</span>
    </div>
    <div class="dk-picker-body">${pickerBodyHTML()}</div>
  </div>`;
}

function renderPicker() {
  const root = document.getElementById('dk-picker');
  if (!root) return;
  root.hidden = !S.picker.open;
  root.innerHTML = S.picker.open ? pickerHTML() : '';
  document.body.classList.toggle('dk-picker-open', S.picker.open);
  if (S.picker.open) {
    const input = qs('#dk-picker-q');
    if (input) input.focus();
  }
}

async function openPicker(target) {
  S.picker = { open: true, target: target || S.route, q: '', items: [], loading: true, error: '' };
  renderPicker();
  try {
    const data = await m5('/studio/products');
    S.picker.items = data.products || [];
  } catch (err) {
    S.picker.error = `${err.message}${err.hint ? ` · ${err.hint}` : ''}`;
  } finally {
    S.picker.loading = false;
    renderPicker();
  }
}

function closePicker() {
  S.picker.open = false;
  renderPicker();
}

/* ---------------- DesignKit 商品图转 PNG 附件（浏览器内转换，不装新依赖） ---------------- */
function blobToPng(blob, name) {
  const base = String(name || 'asset').replace(/[\\/:*?"<>|]/g, '_');
  if (/\.(png|jpe?g)$/i.test(base)) {
    return Promise.resolve(new File([blob], base, { type: blob.type || 'image/png' }));
  }
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement('canvas');
      canvas.width = img.naturalWidth || img.width;
      canvas.height = img.naturalHeight || img.height;
      canvas.getContext('2d').drawImage(img, 0, 0);
      canvas.toBlob((out) => {
        URL.revokeObjectURL(url);
        if (!out) return reject(new Error('图片转 PNG 失败'));
        resolve(new File([out], base.replace(/\.[^.]+$/, '') + '.png', { type: 'image/png' }));
      }, 'image/png');
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('浏览器读不了这张图')); };
    img.src = url;
  });
}

async function attachBriefImages(brief, max = 2) {
  if (!(S.dk.status && S.dk.status.connected)) return 0;
  const existing = new Set((S.dk.uploads || []).map((u) => u.name));
  const candidates = (brief.images || []).filter((i) => i.file_url && i.exists).slice(0, max);
  if (!candidates.length) return 0;
  const fd = new FormData();
  for (const image of candidates) {
    const resp = await fetch(image.file_url, { cache: 'no-store' });
    if (!resp.ok) continue;
    const file = await blobToPng(await resp.blob(), image.filename || `asset-${image.asset_id}.png`);
    if (existing.has(file.name)) continue;
    fd.append('files', file, file.name);
  }
  if (![...fd.keys()].length) return 0;
  const data = await dk('/upload', { method: 'POST', body: fd });
  S.dk.uploads = [...S.dk.uploads, ...(data.files || [])].slice(0, 22);
  return (data.files || []).length;
}


/* ---------------- 图片工具页 ---------------- */
async function openTool(key) {
  const tool = TOOLS[key];
  if (!tool) return;
  S.tool = key;
  S.modules = new Set(tool.modules.slice(0, 4).map((m) => m[0]));
  S.settings.ratio = tool.ratio;
  const draft = sessionStorage.getItem('meitu_prompt');
  if (draft) { S.note = draft; sessionStorage.removeItem('meitu_prompt'); }
  try {
    if (!S.context) await loadContext();
    renderWork();
  } catch (err) {
    viewEl.innerHTML = `<div class="dk-page"><div class="dk-empty">加载商品档案失败：${esc(err.message)}。${esc(err.hint || '')}</div></div>`;
  }
}

function productOptions(query = '') {
  const q = String(query || '').trim().toLowerCase();
  const selected = S.products.find((p) => String(p.id) === String(S.productId));
  let list = S.products.filter((p) => !q || `#${p.id} ${p.title || ''}`.toLowerCase().includes(q));
  if (selected && !list.includes(selected)) list = [selected, ...list];
  if (!list.length) return '<option value="">没有匹配的商品</option>';
  return list.map((p) => `<option value="${esc(p.id)}" ${String(p.id) === String(S.productId) ? 'selected' : ''}>#${esc(p.id)} · ${esc(p.title)}${p.image_ready ? '' : '（档案缺字段）'}</option>`).join('');
}

function productSelectHTML() {
  return `<input id="dk-product-q" class="dk-product-q" value="${esc(S.productSearch)}" placeholder="搜索 #编号 / 商品名" />
    <select id="dk-product">${productOptions(S.productSearch)}</select>`;
}

function baseSrc(b) {
  return b.file_url || (b.ref_item_id ? `/api/v1/m5/reference_file?id=${b.ref_item_id}` : '');
}

function thumbHTML(b) {
  const picked = S.selected.has(b.base_key);
  const src = baseSrc(b);
  const cls = ['dk-thumb', picked ? 'selected' : '', !b.selectable ? 'used' : ''].filter(Boolean).join(' ');
  const label = b.used ? '已用' : b.structure_only ? '只拆结构' : (b.asset_id ? `#${b.asset_id}` : '参考');
  return `<button class="${cls}" data-thumb="${esc(b.base_key)}" type="button" title="${esc(b.warning || b.blocked_reason || '可选')}">
    ${src ? `<img src="${esc(src)}" alt="${esc(b.filename || b.post_id || '底图')}" loading="lazy" />` : '<div class="noimg">未落本地图</div>'}
    <span class="tick">✓</span><span class="badge">${esc(label)}</span>
  </button>`;
}

function attrText(value) {
  if (value == null) return '';
  if (typeof value === 'object') {
    if (value.size) return String(value.size).replace(/x/gi, '×') + (value.unit ? ` ${value.unit}` : '');
    return Object.values(value).filter(Boolean).join(' · ');
  }
  const text = String(value);
  try {
    const parsed = JSON.parse(text);
    if (parsed && typeof parsed === 'object') return attrText(parsed);
  } catch {}
  return text.replace(/x/gi, '×');
}

function productCard() {
  const p = S.context && S.context.product;
  if (!p) return '<div class="dk-empty">先在左侧选一个商品。</div>';
  const attrs = p.attrs || {};
  const brief = currentBrief(p);
  const catFact = brief && brief.facts.find((f) => f.key === 'category_path');
  const category = catFact ? catFact.value.split('>').pop().trim() : (p.category_id || '未分类');
  const keys = ['dimension', 'material', 'capacity', 'color', 'weight', 'load'];
  const labels = { dimension: '尺寸', material: '材质', capacity: '容量', color: '颜色', weight: '重量', load: '承重' };
  const cover = productCover(p, brief);
  const missing = keys.filter((k) => !(attrs[k] && attrs[k].value));
  const chips = keys.filter((k) => attrs[k] && attrs[k].value)
    .map((k) => `<span class="dk-attr">${esc(attrText(attrs[k].value))}</span>`).join('')
    + (missing.length ? `<span class="dk-attr miss">缺 ${missing.length} 项：${missing.map((k) => labels[k]).join(' · ')}</span>` : '');
  const extra = brief ? brief.facts.filter((f) => ['category_path', 'style', 'feature', 'price'].includes(f.key))
    .slice(0, 3).map((f) => `<span class="dk-attr">${esc(f.label)}：${esc(_short(f.value, 42))}</span>`).join('') : '';
  return `<div class="dk-product">
    <div class="ph">${cover ? `<img src="${esc(cover)}" alt="商品素材" />` : '暂无实拍'}</div>
    <div class="info">
      <b>#${esc(p.id)} · ${esc(p.title)}</b>
      <div class="meta">${esc(productStateLabel(p))} · 档案完整度 ${esc(p.completeness)}% · ${p.image_ready ? '字段齐' : '缺字段'} · ${esc(category)}${brief ? ` · ${esc(brief.counts.images)} 张图` : ''}
        <a class="dk-link" href="/pages/商品档案.html?product_id=${esc(p.id)}" style="margin-left:8px">去补档</a>
        <button class="dk-tiny" data-sync-product="${esc(p.id)}" type="button" style="margin-left:6px">${S.syncing ? '同步中…' : (brief ? '重新同步' : '一键同步')}</button></div>
      <div class="attrs">${chips}${extra}</div>
    </div>
  </div>`;
}

function _short(text, limit) {
  const value = String(text || '');
  return value.length <= limit ? value : `${value.slice(0, limit - 1)}…`;
}

function modulesHTML(tool) {
  return tool.modules.map(([key, label, desc]) => {
    const on = S.modules.has(key);
    return `<button class="dk-module ${on ? 'on' : ''}" data-module="${esc(key)}" type="button">
      <b>${esc(label)}</b><small>${esc(desc)}</small><span class="box">✓</span>
    </button>`;
  }).join('');
}

function threadRow() {
  const t = S.context && S.context.thread;
  if (!t) return `<div class="dk-thread"><span class="dot"></span> 未绑定风格线程 <button class="dk-tiny" data-bind="1" type="button">绑定</button></div>`;
  if (t.stale) return `<div class="dk-thread"><span class="dot warn"></span> 线程 stale：${esc(t.stale_reason || '商品档案已更新')} <button class="dk-tiny" data-bind="1" type="button">重绑</button></div>`;
  return `<div class="dk-thread"><span class="dot ok"></span> 风格线程 ${esc(t.style && t.style.lighting ? t.style.lighting : 'active')} <button class="dk-tiny" data-bind="1" type="button">刷新</button></div>`;
}

function batchCard() {
  const batch = (S.context && S.context.batches || [])[0];
  if (!batch) return '';
  const p = batch.progress || {};
  const total = Number(p.total || batch.total || 0);
  const done = Number(p.done || 0);
  const failed = Number(p.failed || 0);
  const width = total ? Math.round((done + failed) / total * 100) : 0;
  return `<div class="dk-batch">
    <div class="dk-batch-head"><b>最近一批 #${esc(batch.id)}</b> ${tag(batch.status)} ${batch.mock ? '<span class="dk-tag ext">演示占位</span>' : ''}<span class="spacer"></span><span class="dk-tag">${esc(batch.model || '—')}</span></div>
    <div class="dk-progress"><i style="width:${width}%"></i></div>
    <div class="dk-batch-note">${done} 成功 · ${failed} 失败 · 共 ${total} 张；提示词版本 v${esc(batch.prompt_version_id || '—')}</div>
  </div>`;
}

function isDemoAsset(a) {
  return !!(a && (a.mock || a.is_test || !a.exists || !a.file_url));
}

function assetRows() {
  return S.assets.filter((a) => a.origin === 'generated' || a.origin === 'edited'
    || ['qa_pending', 'qa_passed', 'qa_failed', 'ready', 'published'].includes(a.status));
}

function assetsHTML() {
  const all = assetRows();
  const shown = S.showMock ? all : all.filter((a) => !isDemoAsset(a));
  if (!shown.length) {
    const hidden = all.length - shown.length;
    return `<div class="dk-empty">还没有真实成品。先补商品底图并跑一次生成。</div>`;
  }
  return `<div class="dk-assets">${shown.map((a) => {
    const demo = isDemoAsset(a);
    const canPick = ['qa_passed', 'ready'].includes(a.status) && !demo && Number(a.ai_disclosed) === 1;
    return `<div class="dk-asset">
      <div class="media-box">${a.mock ? '<div class="noimg">mock 占位：无真实文件</div>' : mediaBox(a.file_url, a.filename)}</div>
      <div class="body">
        <b>#${esc(a.id)} ${esc(demo ? '演示占位' : (a.filename || ''))}</b>
        <div class="row">${tag(a.status)} ${a.ai_disclosed ? '<span class="dk-tag ok">AI 披露</span>' : '<span class="dk-tag todo">缺披露</span>'}</div>
        <div class="acts">
          <button class="dk-tiny" data-qa="${esc(a.id)}" type="button" ${demo ? 'disabled' : ''}>六项 QA</button>
          <button class="dk-tiny" data-parent="${esc(a.id)}" type="button" ${demo ? 'disabled' : ''}>改图父图</button>
          <label class="dk-tiny" style="display:flex;align-items:center;gap:4px;cursor:pointer"><input type="checkbox" data-pick="${esc(a.id)}" ${canPick ? '' : 'disabled'} ${S.selectedAssets.has(a.id) ? 'checked' : ''} /> 进组</label>
        </div>
      </div>
    </div>`;
  }).join('')}</div>`;
}

function qaHTML() {
  if (!S.qaAssetId) return '';
  const checks = [['subject_ok', '主体正确'], ['ratio_ok', '尺寸比例'], ['text_ok', '文字无错'],
    ['material_ok', '材质可信'], ['compliance_ok', '合规无违禁'], ['product_match', '与商品一致']];
  return `<div class="dk-qa-box">
    <h4>六项 QA · 资产 #${esc(S.qaAssetId)}</h4>
    <div class="dk-qa-checks">${checks.map(([k, l]) => `<label><input type="checkbox" class="dk-qa-check" value="${k}" />${esc(l)}</label>`).join('')}</div>
    <div class="dk-qa-row">
      <input id="dk-qa-reviewer" placeholder="复核人（必填）" style="width:150px" />
      <input id="dk-qa-note" placeholder="备注（可空）" style="width:220px" />
      <button class="dk-tiny" id="dk-qa-submit" type="button">提交 QA</button>
      <button class="dk-tiny" id="dk-qa-close" type="button">收起</button>
    </div>
    <div class="dk-action-hint" style="text-align:left">六项逐项勾选，全过才 qa_passed；AI 不能自己签名。</div>
  </div>`;
}

function setsHTML() {
  const sets = S.sets || [];
  return `<div class="dk-subhead"><h3>图组</h3><span>首张封面，顺序可调</span><span class="spacer"></span>
      <button class="dk-tiny" id="dk-export" type="button">导出清单 + 提示词书</button></div>
    <div class="dk-set-row">
      ${sets.length ? sets.map((set) => `<div class="dk-set-card">
        <b>#${esc(set.id)} ${esc(set.title || ('图组 p' + set.product_id))}</b>
        <div class="mini">${esc(set.status)} · ${(set.assets || []).length} 张 · 封面 #${esc(set.hero_asset_id || '—')}</div>
        <div class="strip">${(set.assets || []).map((a) => `<div class="cell">${mediaBox(a.path && !String(a.path).startsWith('mock://') ? `/api/v1/m5/asset_file?id=${a.id}` : '', a.filename)}</div>`).join('')}</div>
      </div>`).join('') : '<div class="dk-empty" style="flex:1">还没有图组。至少 2 张 QA 过的成品 + 确认版权才能建组。</div>'}
    </div>
    <div class="dk-qa-row" style="margin-top:9px">
      <input id="dk-set-title" placeholder="图组标题（可空）" style="width:180px" />
      <select id="dk-set-rights" style="border:1px solid var(--dk-line);border-radius:7px;padding:6px 8px;font:11px var(--dk-font)">
        <option value="">确认成品版权…</option><option value="owned">自有 owned</option><option value="licensed">已授权 licensed</option>
      </select>
      <button class="dk-tiny" id="dk-set-create" type="button">把已选成品建成图组</button>
    </div>
    <div id="dk-export-out" style="margin-top:8px"></div>`;
}

function renderWork() {
  const tool = TOOLS[S.tool];
  if (!tool) return;
  const canGo = S.productId && S.selected.size >= 2;
  const allAssets = assetRows();
  const realAssets = allAssets.filter((a) => !isDemoAsset(a));
  const mockAssets = allAssets.length - realAssets.length;
  viewEl.innerHTML = `<div class="dk-work">
    <aside class="dk-side">
      <div class="dk-side-scroll">
      <div class="dk-sec">
        <div class="dk-sec-title"><span class="dk-step-no">01</span>选商品
          <span class="hint">${currentBrief(currentProduct()) ? '已同步' : '商品档案'}</span></div>
        ${productStepHTML()}
      </div>

      <div class="dk-sec">
        <div class="dk-sec-title"><span class="dk-step-no">02</span>选底图 <span class="dk-help" title="只从商品档案读；缺图先补实拍">?</span><span class="hint" id="dk-base-count">已选 ${S.selected.size} / 3</span></div>
        <div class="dk-tabsline">
          <button class="dk-mini-tab ${S.tab === 'assets' ? 'on' : ''}" data-tab="assets" type="button">商品素材</button>
          <button class="dk-mini-tab ${S.tab === 'refs' ? 'on' : ''}" data-tab="refs" type="button">结构参考</button>
        </div>
        <div class="dk-thumbs" id="dk-thumbs"></div>
        <div class="dk-action-hint" style="text-align:left;margin-top:8px">
          ${S.tab === 'refs' ? '参考图只拆结构，不能直接发布；选 2–3 张再开始。' : '至少 2 张底图；用过一次的底图不能二次进入生成。'}
        </div>
      </div>

      <div class="dk-sec">
        <div class="dk-sec-title"><span class="dk-step-no">03</span>生成设置</div>
        <div class="dk-triple">
          <div class="dk-field"><label>平台</label><select id="dk-platform">${['TikTok', 'Amazon', '淘宝天猫', '1688', '独立站'].map((x) => `<option ${S.settings.platform === x ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
          <div class="dk-field"><label>语言</label><select id="dk-language">${['英文', '中文', '双语'].map((x) => `<option ${S.settings.language === x ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
          <div class="dk-field"><label>比例</label><select id="dk-ratio">${['1:1', '4:5', '9:16', '16:9'].map((x) => `<option ${S.settings.ratio === x ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
        </div>
        <div class="dk-field"><label>画面风格</label><select id="dk-style">${['棚拍', '生活场景', '白底', '极简', '户外'].map((x) => `<option ${S.settings.style === x ? 'selected' : ''}>${x}</option>`).join('')}</select></div>
        ${threadRow()}
      </div>

      <div class="dk-sec">
        <div class="dk-sec-title"><span class="dk-step-no">04</span>商品卖点 & 生成要求 <span class="hint">同步后可改</span></div>
        <div class="dk-field"><textarea id="dk-note" rows="5" placeholder="点上方「一键同步」，或手写卖点、使用人群、不能改的结构…">${esc(S.note)}</textarea></div>
        <div class="dk-action-hint" style="text-align:left">只写商品档案里有的事实；缺的字段先补，不在这里编。</div>
      </div>

      <div class="dk-sec">
        <div class="dk-sec-title"><span class="dk-step-no">05</span>包含模块 <span class="hint">写入提示词</span></div>
        <div class="dk-modules">${modulesHTML(tool)}</div>
      </div>
      </div>

      <div class="dk-side-action">
        <button class="dk-primary" id="dk-go" type="button" ${canGo ? '' : 'disabled'}>开始生成${esc(tool.name)}</button>
        <div class="dk-action-hint" id="dk-go-hint">${canGo ? `已选 ${S.selected.size} 张底图 · 每个底图产出 1 张` : '先选商品，并勾选 2–3 张底图'}</div>
      </div>
    </aside>

    <section class="dk-canvas">
      <div class="dk-canvas-head">
        <div><h2>${esc(tool.name)}</h2><p>${esc(tool.desc)}</p></div>
        <div class="right"><span class="dk-tag ok">已接入</span><span class="dk-tag">AI 披露</span>
          <button class="dk-tiny" id="dk-refresh" type="button">刷新</button></div>
      </div>
      <div class="dk-panel-note ${S.mock ? 'warn' : ''}" id="dk-mode-note">
        ${S.mock ? '演示模式：未配置图片模型 Key，生成只登记 mock 占位，不能 QA、不能进图组、不能发布。' : '真实通道已配置；生成结果落本地文件，过六项 QA 才能进图组。'}
      </div>
      ${productCard()}
      ${syncReceiptHTML()}
      ${batchCard()}
      <div class="dk-subhead"><h3>成品</h3><span>${realAssets.length} 张真实 · ${mockAssets} 张演示占位</span><span class="spacer"></span>
        ${mockAssets ? `<button class="dk-tiny" id="dk-toggle-mock" type="button">${S.showMock ? '隐藏演示占位' : '显示演示占位'}</button>` : ''}
      </div>
      ${assetsHTML()}
      ${qaHTML()}
      <details class="dk-adv"><summary>局部改图（按区域，高级）</summary>
      <div class="dk-subhead"><h3>局部改图</h3><span>只改区域，不整图重绘</span></div>
      <div class="dk-qa-row">
        <select id="dk-edit-parent" style="border:1px solid var(--dk-line);border-radius:7px;padding:6px 8px;font:11px var(--dk-font);min-width:170px">
          <option value="">选一张 QA 过的父图</option>
          ${S.assets.filter((a) => ['qa_passed', 'ready'].includes(a.status) && !isDemoAsset(a)).map((a) => `<option value="${esc(a.id)}">#${esc(a.id)} ${esc(a.filename || '')}</option>`).join('')}
        </select>
        <input id="dk-edit-x" type="number" step="0.01" min="0" max="1" placeholder="x 0–1" style="width:74px" />
        <input id="dk-edit-y" type="number" step="0.01" min="0" max="1" placeholder="y 0–1" style="width:74px" />
        <input id="dk-edit-w" type="number" step="0.01" min="0" max="1" placeholder="w 0–1" style="width:74px" />
        <input id="dk-edit-h" type="number" step="0.01" min="0" max="1" placeholder="h 0–1" style="width:74px" />
        <input id="dk-edit-prompt" placeholder="只改这块什么，例如：把边缘纹理改细" style="flex:1;min-width:180px" />
        <button class="dk-tiny" id="dk-edit-submit" type="button">提交改图</button>
      </div>
      </details>
      ${setsHTML()}
    </section>
  </div>`;
  renderThumbs();
}

function renderThumbs() {
  const list = S.tab === 'refs' ? S.refs : S.bases;
  const root = qs('#dk-thumbs');
  if (!root) return;
  root.innerHTML = list.length ? list.map(thumbHTML).join('')
    : `<button class="dk-upload" data-goto-product="1" type="button" style="grid-column:1/-1">
        <span class="plus">＋</span>
        <b>${S.tab === 'refs' ? '添加结构参考' : '添加商品原图'}</b>
        <small>${S.tab === 'refs' ? '从 ins 学习参考采集；参考原图只拆结构，不直接发布' : '同一商品，最多 3 张；从商品档案读取自有实拍'}</small>
      </button>`;
  const count = qs('#dk-base-count');
  if (count) count.textContent = `已选 ${S.selected.size} / 3`;
}

/* ---------------- 图片动作 ---------------- */
function buildPrompt(tool) {
  const product = S.context && S.context.product;
  const labels = tool.modules.filter(([k]) => S.modules.has(k)).map(([, l]) => l);
  let prompt = `为商品「${product ? product.title : ''}」生成${tool.name}。包含模块：${labels.join('、') || '首屏主视觉'}。`;
  prompt += `目标平台 ${S.settings.platform}；语言 ${S.settings.language}；比例 ${S.settings.ratio}；风格 ${S.settings.style}。`;
  prompt += '只写商品档案里有的事实，不改商品结构，不生成前后对比或真实买家证言。';
  const note = qs('#dk-note') ? qs('#dk-note').value.trim() : S.note;
  if (note) prompt += `补充要求：${note}`;
  return prompt;
}

async function startKit() {
  if (S.busy) return;
  const tool = TOOLS[S.tool];
  const bases = [...S.selected];
  if (!S.productId) return toast('先在左侧选商品', 'warn');
  if (bases.length < 2) return toast('至少选 2 张商品实拍底图', 'warn');
  const btn = qs('#dk-go');
  S.busy = true;
  if (btn) { btn.disabled = true; btn.textContent = '生成中…'; }
  try {
    let thread = S.context && S.context.thread;
    if (!thread || thread.stale) {
      await m5('/studio/conversation_bind', {
        method: 'POST',
        body: {
          product_id: S.productId, account_handle: S.account,
          conversation_id: `meitu-${S.productId}-${S.account || 'default'}-${Date.now()}`,
        },
      });
      await loadContext({ keep: true });
      thread = S.context.thread;
    }
    const prompt = buildPrompt(tool);
    const batch = await m5('/studio/batch_create', {
      method: 'POST',
      body: { product_id: S.productId, account_handle: S.account, bases, ratio: S.settings.ratio, prompt },
    });
    S.selected.clear();
    toast(`图批 #${batch.id} 已创建：${batch.done || 0}/${batch.total || bases.length} 张`, batch.failed ? 'warn' : 'ok');
    await loadContext({ keep: true });
    renderWork();
  } catch (err) {
    toast(`${err.message}${err.hint ? `（${err.hint}）` : ''}`, 'bad');
  } finally {
    S.busy = false;
    if (btn) { btn.disabled = false; btn.textContent = `开始生成${tool.name}`; }
  }
}

async function bindThread() {
  try {
    await m5('/studio/conversation_bind', {
      method: 'POST',
      body: {
        product_id: S.productId, account_handle: S.account,
        conversation_id: `meitu-${S.productId}-${S.account || 'default'}-${Date.now()}`,
      },
    });
    toast('风格线程已绑定', 'ok');
    await loadContext({ keep: true });
    renderWork();
  } catch (err) { toast(err.message, 'bad'); }
}

async function submitQA() {
  const checks = {};
  qsa('.dk-qa-check').forEach((n) => { checks[n.value] = n.checked; });
  const reviewer = qs('#dk-qa-reviewer').value.trim();
  if (!reviewer) return toast('复核人必填', 'warn');
  const note = qs('#dk-qa-note').value.trim();
  try {
    const data = await m5('/qa', { method: 'POST', body: { asset_id: S.qaAssetId, checks, reviewer, note } });
    toast(`QA ${data.passed ? '通过' : '未通过'} → ${STATUS_LABEL[data.status] || data.status}`, data.passed ? 'ok' : 'warn');
    S.qaAssetId = null;
    await loadContext({ keep: true });
    renderWork();
  } catch (err) { toast(err.message, 'bad'); }
}

async function createSet() {
  const rights = qs('#dk-set-rights').value;
  const ids = [...S.selectedAssets];
  if (ids.length < 2) return toast('至少选 2 张 QA 过的成品', 'warn');
  if (!rights) return toast('先确认成品版权', 'warn');
  try {
    const set = await m5('/set_create', {
      method: 'POST',
      body: { product_id: S.productId, asset_ids: ids, rights_status: rights, title: qs('#dk-set-title').value.trim() || null },
    });
    toast(`图组 #${set.id} 已建`, 'ok');
    S.selectedAssets.clear();
    await loadContext({ keep: true });
    renderWork();
  } catch (err) { toast(err.message, 'bad'); }
}

async function exportSets() {
  try {
    const sets = S.sets || [];
    const latest = sets[0];
    const params = latest ? `?set_id=${latest.id}` : `?product_id=${S.productId}`;
    const data = await m5(`/export_group${params}`);
    const links = (data.files || []).map((f) => `<a class="dk-link" href="${esc(f.url)}" target="_blank" rel="noopener" style="margin-right:8px">${esc(f.name)}</a>`).join('');
    qs('#dk-export-out').innerHTML = `<div class="dk-panel-note">导出 ${data.assets ? data.assets.length : 0} 张；封面 #${esc(data.cover_asset_id)}；${esc(data.set_status || '')}<br>${links || '没有可下载文件'}</div>`;
  } catch (err) { toast(err.message, 'bad'); }
}

async function submitEdit() {
  const parentId = Number(qs('#dk-edit-parent').value);
  if (!parentId) return toast('先选一张 QA 过的父图', 'warn');
  const region = {
    x: Number(qs('#dk-edit-x').value), y: Number(qs('#dk-edit-y').value),
    w: Number(qs('#dk-edit-w').value), h: Number(qs('#dk-edit-h').value),
  };
  if ([region.x, region.y, region.w, region.h].some((v) => !Number.isFinite(v))) return toast('区域四个数字都要填（0–1）', 'warn');
  if (region.w <= 0 || region.h <= 0) return toast('区域宽高必须大于 0', 'warn');
  const prompt = qs('#dk-edit-prompt').value.trim();
  if (!prompt) return toast('写清局部改图要求', 'warn');
  try {
    const data = await m5('/edit', { method: 'POST', body: { parent_asset_id: parentId, region, prompt } });
    toast(`改图完成：资产 #${data.asset.id}`, data.asset.mock ? 'warn' : 'ok');
    await loadContext({ keep: true });
    renderWork();
  } catch (err) { toast(err.message, 'bad'); }
}

/* ---------------- 视频工具页 ---------------- */
const STAGES = [['brief', '需求'], ['direction', '方向'], ['prompt', '提示词'], ['qc', '质检'],
  ['generate', '生成'], ['return', '回传'], ['review', '诊断'], ['publish', '发布']];

function stageIndex(stage) {
  const list = STAGES.map(([k]) => k);
  return stage === 'done' ? list.length - 1 : Math.max(0, list.indexOf(stage));
}

async function openVideo() {
  try {
    if (!S.products.length) await loadContext();
    await loadVideoList();
    renderVideo();
  } catch (err) {
    viewEl.innerHTML = `<div class="dk-page"><div class="dk-empty">视频生产单加载失败：${esc(err.message)}</div></div>`;
  }
}

async function loadVideoList(selectId) {
  const [status, list] = await Promise.all([
    m6('/studio_status'),
    (async () => {
      const params = new URLSearchParams({ page: '1', size: '100' });
      if (S.video.stage) params.set('stage', S.video.stage);
      const payload = await fetch(`/api/v1/m6/productions?${params}`, { cache: 'no-store' }).then(parse);
      return payload;
    })(),
  ]);
  S.video.status = status;
  S.video.list = list || [];
  if (selectId) S.video.detail = await m6(`/production?id=${selectId}`);
  else if (S.video.detail && !S.video.list.some((p) => Number(p.id) === Number(S.video.detail.id))) S.video.detail = S.video.list.length ? await m6(`/production?id=${S.video.list[0].id}`) : null;
  else if (!S.video.detail && S.video.list.length) S.video.detail = await m6(`/production?id=${S.video.list[0].id}`);
}

function videoQueueHTML() {
  const s = S.video.status || {};
  const p = currentProduct();
  const brief = currentBrief(p);
  const vb = S.video.brief;
  const cover = p ? productCover(p, brief) : '';
  return `<aside class="dk-queue">
    <div class="dk-queue-head"><b>视频创作</b>
      <select id="vid-filter">
        <option value="">全部阶段</option>
        ${STAGES.map(([k, l]) => `<option value="${k}" ${S.video.stage === k ? 'selected' : ''}>${l}</option>`).join('')}
      </select>
    </div>
    <div class="dk-video-pick">
      <div class="dk-sec-title"><span class="dk-step-no">01</span>选商品 <span class="hint">${brief ? '已同步' : '商品档案'}</span></div>
      ${p ? `<div class="dk-video-cur">
        <span class="ph">${cover ? `<img src="${esc(cover)}" alt="" loading="lazy" />` : '无图'}</span>
        <span class="txt"><b>#${esc(p.id)} · ${esc(_short(p.title, 40))}</b>
          <small>${esc(productStateLabel(p))} · 完整度 ${esc(p.completeness)}%${brief ? ` · ${esc(brief.counts.images)} 张图` : ''}</small></span>
      </div>` : '<div class="dk-video-cur empty">还没选商品</div>'}
      <div class="dk-pick-actions">
        <button class="dk-tiny" data-pick-product="video" type="button">从档案选择</button>
        <button class="dk-tiny primary" data-sync-product="${p ? esc(p.id) : ''}" data-sync-target="video" type="button" ${p ? '' : 'disabled'}>${brief ? '重新同步' : '一键同步'}</button>
      </div>
    </div>
    <div class="dk-queue-stats">
      <span>生产单 ${s.productions ?? '—'}</span><span>版本 ${s.prompts ?? '—'}</span><span>成片 ${s.videos ?? '—'}</span><span>blocked ${s.blocked ?? '—'}</span>
    </div>
    <div class="dk-queue-scroll">
    ${S.video.list.length ? S.video.list.map((p) => `<button class="dk-prod-item ${S.video.detail && Number(p.id) === Number(S.video.detail.id) ? 'active' : ''}" data-prod="${esc(p.id)}" type="button">
      <span class="code">${esc(p.production_code || '—')}</span>
      <b>${/^demo\b/i.test(p.title || p.product_title || '') ? '<span class="dk-tag ext">演示</span> ' : ''}${esc(p.title || p.product_title || '—')}</b>
      <span class="meta">${esc((STAGES.find(([k]) => k === p.stage) || [, p.stage])[1])} · ${esc(p.status || '—')} · ${esc(p.next_action || '')}</span>
    </button>`).join('') : '<div class="dk-empty" style="padding:16px">还没有生产单。</div>'}
    </div>
    <div class="dk-new-prod">
      <div class="dk-sec-title"><span class="dk-step-no">02</span>新建生产单 <span class="hint">brief 写入卖点</span></div>
      <div class="dk-field"><label>商品（换商品会让下一条 brief 重新取档案）</label><select id="vid-product">${productOptions()}</select></div>
      <div class="dk-field"><label>受众</label><input id="vid-audience" value="${esc(vb ? vb.audience : '')}" placeholder="US TikTok shopper" /></div>
      <div class="dk-field"><label>场景</label><input id="vid-scene" value="${esc(vb ? vb.scene : '')}" placeholder="living room / bedroom" /></div>
      <div class="dk-field"><label>卖点（只写档案事实）</label><textarea id="vid-selling" rows="3" placeholder="先一键同步，或手写">${esc(vb ? vb.selling_point : '')}</textarea></div>
      <div style="display:flex;gap:7px">
        <select id="vid-duration" style="flex:1;border:1px solid var(--dk-line);border-radius:7px;padding:6px;font:11px var(--dk-font)">
          <option value="15">15 秒</option><option value="33" selected>33 秒</option><option value="45">45 秒</option>
        </select>
        <select id="vid-ratio" style="flex:1;border:1px solid var(--dk-line);border-radius:7px;padding:6px;font:11px var(--dk-font)">
          <option value="9:16" selected>9:16</option><option value="1:1">1:1</option><option value="16:9">16:9</option>
        </select>
      </div>
      <button class="dk-primary" id="vid-create" type="button" style="margin-top:7px">建单</button>
      <div class="dk-action-hint" style="text-align:left;margin-top:6px">建单只写入生产队列；方向、提示词、QC 仍要逐段过。</div>
    </div>
  </aside>`;
}

function videoDetailHTML() {
  const p = S.video.detail;
  if (!p) return '<div class="dk-empty">选左侧一条生产单查看八段状态；或先建单。</div>';
  const spec = p.spec || {};
  const idx = stageIndex(p.stage);
  const latestPrompt = (p.prompts || [])[0];
  const validVideo = (p.videos || []).find((v) => v.status === 'valid');
  const gen = (p.generations || [])[0];
  const isCur = (n) => (n === 1 ? idx <= 1 : n === 7 ? idx >= 7 : idx === n);
  const secClass = (n) => `dk-vid-sec ${S.video.focus && isCur(n) ? 'current' : ''}`;
  return `<div class="dk-video-detail ${S.video.focus ? 'focus' : ''}">
    <div class="dk-canvas-head">
      <div><h2>${/^demo\b/i.test(p.title || p.product_title || '') ? '<span class="dk-tag ext">演示</span> ' : ''}${esc(p.title || '生产单')}</h2><p>${esc(p.production_code)} · ${esc(p.product_title || '')} · 批次 ${esc(p.batch_id || '—')}</p></div>
      <div class="right">${tag(p.status)} ${p.blocked_reason ? '<span class="dk-tag todo">blocked</span>' : ''}
        <button class="dk-tiny" id="vid-focus" type="button">${S.video.focus ? '展开全部阶段' : '只看当前阶段'}</button>
      </div>
    </div>
    <div class="dk-track">${STAGES.map(([k, l], i) => {
      const cls = p.stage === 'done' || i < idx ? 'done' : i === idx ? 'on' : '';
      return `<div class="dk-track-step ${cls}"><div class="n">${String(i + 1).padStart(2, '0')}</div><div class="t">${l}</div><div class="o">${i === idx ? '当前' : cls === 'done' ? '完成' : '未到'}</div></div>`;
    }).join('')}</div>
    ${p.blocked_reason ? `<div class="dk-panel-note danger"><b>blocked_reason：</b>${esc(p.blocked_reason)}。停在本段，不自动往下跳。</div>` : ''}
    <div class="dk-panel-note">
      受众 ${esc(spec.audience || '—')} · 场景 ${esc(spec.scene || '—')} · 卖点 ${esc(spec.selling_point || '—')} · ${esc(String(spec.duration_s ?? '—'))}s / ${esc(spec.ratio || '—')} · 预算 ${esc(String(spec.budget_points ?? '—'))} 点
    </div>

    <div class="${secClass(1)}" data-sec="1"><h3>02 方向 · 三个并存</h3>
      <div class="dk-dir-grid">${(p.directions || []).map((d) => `<div class="dk-dir ${Number(d.selected) ? 'sel' : ''}">
        <h4>${esc(d.title)} ${Number(d.selected) ? '<span class="dk-tag ok">已选</span>' : ''}</h4>
        <p>${esc(d.concept)}</p><p class="hook">钩子：${esc(d.hook)}</p>
        <p class="score">score ${Number(d.score || 0).toFixed(2)} · ${esc(d.rationale || '')}</p>
        ${p.stage === 'brief' || p.stage === 'direction' ? `<button class="dk-tiny" data-dir="${esc(d.id)}" type="button" style="margin-top:7px">选这个方向</button>` : ''}
      </div>`).join('') || '<div class="dk-empty">还没有方向。</div>'}</div>
    </div>

    <div class="${secClass(2)}" data-sec="2"><h3>03 提示词 · 版本链</h3>
      ${(p.prompts || []).length ? `<table class="dk-table"><thead><tr><th>版本</th><th>状态</th><th>时长 / 比例</th><th>变更</th><th>校验</th></tr></thead><tbody>
        ${(p.prompts || []).map((v) => `<tr><td class="mono">v${esc(v.version_no)}</td><td>${esc(v.status)}</td><td class="mono">${esc(v.duration_s ?? '—')}s / ${esc(v.ratio || '—')}</td><td>${esc(v.change_note || '—')}</td><td>${v.checks && v.checks.guard ? (v.checks.guard.pass ? 'guard pass' : 'guard fail') : '未跑'}</td></tr>`).join('')}
      </tbody></table>` : '<div class="dk-empty">还没有 prompt。选方向后写 v1；质检 must-fix 清零才能进生成。</div>'}
      ${(p.stage === 'prompt' || p.stage === 'qc') ? `<form class="dk-form" id="prompt-form">
        <div class="full"><label>prompt 文本（留空则按方向与商品事实生成）</label><textarea id="prompt-text" rows="2" placeholder="钩子 / 演示 / 卖点 / CTA"></textarea></div>
        <div><label>钩子</label><input id="prompt-hook" placeholder="POV: ..." /></div>
        <div><label>CTA（可留空看 QC 拦截）</label><input id="prompt-cta" placeholder="Tap the product card to check the size chart." /></div>
        <div class="full"><label>变更说明</label><input id="prompt-note" placeholder="v2 收紧 CTA" /></div>
        <div class="actions"><button class="dk-primary" type="submit" style="width:auto;padding:0 16px">新建 prompt 版本</button><button class="dk-tiny" id="run-qc" type="button">跑质检</button></div>
      </form>` : ''}
    </div>

    <div class="${secClass(3)}" data-sec="3"><h3>04 质检 · must-fix 清零才放行</h3>
      ${(p.checks || []).length ? (p.checks || []).slice(0, 3).map((c) => `<div class="dk-panel-note ${c.passed ? '' : 'danger'}"><b>#${esc(c.id)} ${c.passed ? '通过' : '未通过'}</b> · must_fix=${esc(c.must_fix ?? 0)} · issues=${esc((c.issues || []).length)}${(c.issues || []).length ? `<ul style="margin:6px 0 0;padding-left:16px">${(c.issues || []).map((i) => `<li>${esc(i.severity)} · ${esc(i.section)}：${esc(i.evidence)} → ${esc(i.recommendation || '')}</li>`).join('')}</ul>` : ''}</div>`).join('') : '<div class="dk-empty">还没有质检记录。</div>'}
      ${p.stage === 'qc' ? `<form class="dk-form" id="qc-form"><div><label>确认人</label><input id="qc-by" placeholder="填写真实确认人" /></div><div class="actions"><button class="dk-primary" type="submit" style="width:auto;padding:0 16px">确认 QC 并进生成</button></div></form>` : ''}
    </div>

    <div class="${secClass(4)}" data-sec="4"><h3>05 生成 · 任务卡</h3>
      ${gen ? `<div class="dk-panel-note"><b>${esc(gen.channel)}</b> · ${esc(gen.project_url)} · ${esc(gen.budget_points)} 点 · ${esc(gen.status)}</div>` : '<div class="dk-empty">还没有生成任务卡。</div>'}
      ${p.stage === 'generate' ? `<div style="display:flex;gap:8px;margin-bottom:8px"><a class="dk-ext" href="https://www.designkit.cn/" target="_blank" rel="noopener">在 DesignKit 生成</a><span class="dk-action-hint" style="text-align:left;margin:0">外部产出必须把项目链接或成片回传，页面不代填。</span></div>
      <form class="dk-form" id="generation-form">
        <div><label>点数（≤ brief 预算）</label><input id="gen-budget" type="number" value="${esc(String(spec.budget_points || 60))}" /></div>
        <div><label>通道</label><input id="gen-channel" value="designkit" /></div>
        <div class="full"><label>外部工具项目链接（真实粘贴）</label><input id="gen-project" placeholder="把 DesignKit 任务链接粘回来" /></div>
        <div class="actions"><button class="dk-primary" type="submit" style="width:auto;padding:0 16px">提交生成任务卡</button></div>
      </form>` : ''}
    </div>

    <div class="${secClass(5)}" data-sec="5"><h3>06 回传 · ffprobe 校验</h3>
      ${validVideo ? `<div class="dk-video-player"><video controls preload="metadata" src="/api/v1/m6/video_file?id=${esc(validVideo.id)}"></video></div>
        <div class="dk-video-meta">${esc(validVideo.filename || '')} · ${esc(validVideo.width || '—')}×${esc(validVideo.height || '—')} · ${validVideo.duration_s == null ? '—' : Number(validVideo.duration_s).toFixed(2)}s · 水印 ${esc(validVideo.watermark_status || '—')}</div>`
        : '<div class="dk-empty">还没有校验通过的成片。</div>'}
      ${(p.videos || []).filter((v) => v.status !== 'valid').map((v) => `<div class="dk-panel-note danger">${esc(v.filename || '—')} · ${esc(v.status)} ${v.blocked_reason ? `· ${esc(v.blocked_reason)}` : ''}</div>`).join('')}
      ${p.stage === 'return' ? `<form class="dk-form" id="return-form">
        <div class="full"><label>MP4 / MOV 文件</label><input id="return-file" type="file" accept="video/mp4,video/quicktime,.mp4,.mov,.m4v" /></div>
        <div><label>水印人工确认</label><select id="return-watermark"><option value="absent">确认画面无第三方水印</option><option value="present">发现第三方水印</option></select></div>
        <div class="full"><label class="dk-check-line"><input type="checkbox" id="return-checked" /> 已逐帧看过首帧与水印</label></div>
        <div class="actions"><button class="dk-primary" type="submit" style="width:auto;padding:0 16px">回传并校验</button></div>
      </form>
      <div class="dk-action-hint" style="text-align:left;margin-top:6px">时长 ±2s、短边 ≥540px / 长边 ≥960px、比例 9:16 / 1:1 / 16:9；不过就落 blocked_reason 并停在回传。</div>` : ''}
    </div>

    <div class="${secClass(6)}" data-sec="6"><h3>07 诊断 · 人判定</h3>
      ${(p.diagnoses || []).length ? (p.diagnoses || []).map((d) => `<div class="dk-panel-note ${d.verdict === 'pass' ? '' : 'danger'}"><b>${esc(d.verdict)}</b> · ${esc(d.summary || '')}</div>`).join('') : '<div class="dk-empty">还没有诊断记录。</div>'}
      ${p.stage === 'review' ? `<form class="dk-form" id="review-form">
        <div class="full"><label>诊断摘要</label><input id="review-summary" placeholder="写清看了哪些点、结论是什么" /></div>
        <div><label>返工问题分类</label><input id="review-category" value="structure" /></div>
        <div><label>返工问题（不填只能通过）</label><input id="review-issue" placeholder="例如：首帧没有商品" /></div>
        <div class="actions"><button class="dk-primary" type="button" id="review-pass" style="width:auto;padding:0 16px">通过，进发布</button><button class="dk-tiny" type="button" id="review-rework">返工到 prompt</button></div>
      </form>` : ''}
    </div>

    <div class="${secClass(7)}" data-sec="7"><h3>08 发布 · 交接</h3>
      ${p.stage === 'publish' ? `<form class="dk-form" id="handoff-form">
        <div><label>TikTok 账号</label><input id="handoff-account" value="demo_us_01" /></div>
        <div><label>排期（本地时区）</label><input id="handoff-schedule" type="datetime-local" value="2026-01-15T18:00" /></div>
        <div class="full"><label>文案</label><input id="handoff-caption" value="${esc(latestPrompt && latestPrompt.sections ? (latestPrompt.sections.hook || '') : '')}" /></div>
        <div class="actions"><button class="dk-primary" type="submit" style="width:auto;padding:0 16px">送到发布工作台</button></div>
      </form>` : '<div class="dk-action-hint" style="text-align:left">诊断通过后，这里出现「送到发布工作台」。</div>'}
    </div>

    <div class="${secClass(8)}" data-sec="8"><h3>事件留痕</h3>
      ${(p.events || []).length ? (p.events || []).map((e) => `<div class="dk-video-meta">${esc((e.created_at || '').slice(0, 16).replace('T', ' '))} · ${esc(e.event_type)} <span style="color:var(--dk-muted)">${esc(e.from_stage || '—')} → ${esc(e.to_stage || '—')} · ${esc(e.actor || '—')}</span></div>`).join('') : '<div class="dk-empty">还没有事件。</div>'}
    </div>
  </div>`;
}

function renderVideo() {
  const p = S.video.detail;
  viewEl.innerHTML = `<div class="dk-video-work">
    ${videoQueueHTML()}
    ${videoDetailHTML()}
  </div>`;
}

/* ---------------- 资产库 / 图像处理 ---------------- */
async function openAssets() {
  try {
    if (!S.context) await loadContext();
    const [setsPayload] = await Promise.all([
      m5('/sets'),
      loadVideoList(),
      (async () => {
        if (!S.dk.status) await loadDkStatus();
        if (S.dk.status && S.dk.status.connected) await loadDkRooms();
      })().catch(() => {}),
    ]);
    const sets = (setsPayload && setsPayload.sets) || [];
    const videos = S.video.list || [];
    const dkRooms = S.dk.rooms || [];
    document.getElementById('view-assets').innerHTML = `<div class="dk-page">
      <h2>资产库</h2>
      <p class="lead">图片图组与视频生产单放在同一处；只有回传校验通过的才算成片，参考原图和 mock 占位不会混进来。</p>
      <div class="dk-subhead"><h3>图片图组</h3><span>${sets.length} 组</span></div>
      <div class="dk-asset-grid">
        ${sets.length ? sets.map((set) => `<div class="dk-big-card">
          <div class="cover cover-1">${icon('layers')}</div>
          <b>#${esc(set.id)} ${esc(set.title || ('图组 p' + set.product_id))}</b>
          <p>${esc(set.status)} · ${(set.assets || []).length} 张 · 封面 #${esc(set.hero_asset_id || '—')}</p>
          <div class="row"><a class="dk-link" href="#${esc(TOOLS['product-kit'] ? 'product-kit' : 'home')}">回到套图</a></div>
        </div>`).join('') : '<div class="dk-empty" style="grid-column:1/-1">还没有图组。先做一套图并过 QA。</div>'}
      </div>
      <div class="dk-subhead" style="margin-top:24px"><h3>视频生产单</h3><span>${videos.length} 条 · ${videos.filter((p) => (p.videos || []).some((v) => v.status === 'valid')).length} 条已有成片</span></div>
      <div class="dk-asset-grid">
        ${videos.length ? videos.map((p) => {
          const valid = (p.videos || []).find((v) => v.status === 'valid');
          return `<div class="dk-big-card">
            <div class="cover cover-2">${icon('video')}</div>
            <b>${/^demo\b/i.test(p.title || p.product_title || '') ? '<span class="dk-tag ext">演示</span> ' : ''}${esc(p.title || p.product_title || '—')}</b>
            <p>${esc(p.production_code || '')} · ${esc((STAGES.find(([k]) => k === p.stage) || [, p.stage])[1])}</p>
            <div class="row">${valid ? '<span class="dk-tag ok">已有合格成片</span>' : '<span class="dk-tag">未回传</span>'}<a class="dk-link" href="#video">查看</a></div>
          </div>`;
        }).join('') : '<div class="dk-empty" style="grid-column:1/-1">还没有视频生产单。</div>'}
      </div>
      <div class="dk-subhead" style="margin-top:24px"><h3>DesignKit 任务</h3><span>${dkRooms.length} 个房间 · 外部产物单独存放</span></div>
      <div class="dk-asset-grid">
        ${dkRooms.length ? dkRooms.slice(0, 4).map((room) => `<div class="dk-big-card dk-dk-asset-card">
          <div class="cover ${room.cover ? 'has-img' : 'cover-4'}">${room.cover ? `<img src="${esc(room.cover)}" alt="" loading="lazy" referrerpolicy="no-referrer" />` : icon('spark')}</div>
          <b>${esc(room.title)}</b>
          <p>${esc(room.output_count || 0)} 张（最近） · ${room.status === 'waiting' ? '待回复' : room.status === 'has_artifacts' ? '可下载' : '待生成'}</p>
          <div class="row"><a class="dk-link" href="#designkit" data-dk-room-preview="${esc(room.room_id)}">查看任务</a><span class="dk-tag ext">DesignKit</span></div>
        </div>`).join('') : '<div class="dk-empty" style="grid-column:1/-1">还没有 DesignKit 任务；去设计任务页新建，或先在网页端生成。</div>'}
      </div>
    </div>`;
  } catch (err) {
    document.getElementById('view-assets').innerHTML = `<div class="dk-page"><div class="dk-empty">资产库加载失败：${esc(err.message)}</div></div>`;
  }
}

function renderImageTools() {
  const cards = [
    { name: '智能抠图', desc: '人像/商品去背景，输出透明 PNG 或纯白底。走 DesignKit 任务，按实际账单扣美豆。', preset: 'cutout', cover: 'cover-3', icon: 'cutout' },
    { name: '变清晰', desc: '低分辨率原图先修复，再进套图流程；不要用放大图冒充实拍。', preset: 'clarity', cover: 'cover-6', icon: 'clarity' },
    { name: 'AI 扩图', desc: '补画布适配 4:5 / 9:16；延展区域不得改变商品结构。', preset: 'expand', cover: 'cover-8', icon: 'expand' },
    { name: '白底精修', desc: '换纯白底，保留真实比例与材质；输出电商主图规格。', preset: 'white-bg', cover: 'cover-7', icon: 'cutout' },
  ];
  const p = currentProduct();
  const brief = currentBrief(p);
  const cover = p ? productCover(p, brief) : '';
  document.getElementById('view-image-tools').innerHTML = `<div class="dk-page">
    <h2>图像处理</h2>
    <p class="lead">这一组已接到 DesignKit CLI 任务通道：上传原图 → 建任务 → 产物下载；外部图不直接当自有实拍，回填后仍走本地 QA。</p>
    <div class="dk-pick-strip">
      <div class="who"><span class="dk-step-no">01</span><b>选商品</b>
        ${p ? `<span class="ph">${cover ? `<img src="${esc(cover)}" alt="" loading="lazy" />` : '无图'}</span><span class="t">#${esc(p.id)} · ${esc(_short(p.title, 46))} <small>${esc(productStateLabel(p))}${brief ? ` · ${esc(brief.counts.images)} 图 / ${esc(brief.counts.selling_points)} 卖点` : ''}</small></span>` : '<span class="t muted">未选；只做参考图处理也可以不进商品</span>'}
      </div>
      <div class="acts">
        <button class="dk-tiny" data-pick-product="image-tools" type="button">从商品档案选择</button>
        <button class="dk-tiny primary" data-sync-product="${p ? esc(p.id) : ''}" data-sync-target="image-tools" type="button" ${p ? '' : 'disabled'}>${brief ? '重新同步' : '一键同步'}</button>
      </div>
    </div>
    <div class="dk-asset-grid">
      ${cards.map((c) => `<div class="dk-big-card">
        <div class="cover ${c.cover}">${icon(c.icon)}</div>
        <b>${esc(c.name)}</b><p>${esc(c.desc)}</p>
        <div class="row"><a class="dk-link" href="#designkit-new" data-image-preset="${esc(c.preset)}" data-dk-preset="${esc(c.preset)}">在工作台建任务</a><a class="dk-link" href="https://www.designkit.cn/" target="_blank" rel="noopener">网页打开 ↗</a><span class="dk-tag ext">CLI 任务</span></div>
      </div>`).join('')}
    </div>
    <div class="dk-panel-note" style="margin-top:14px">外部产出回填：抠图/变清晰/扩图完成后，把成品上传回商品档案，标清来源；不要直接进 ready。<a class="dk-link" href="/pages/商品档案.html">去商品档案</a> · <a class="dk-link" href="#designkit">任务产物</a></div>
  </div>`;
}

/* ---------------- DesignKit 任务 ---------------- */
async function dk(path, options = {}) {
  const headers = { Accept: 'application/json', ...(options.headers || {}) };
  let body = options.body;
  if (body && typeof body !== 'string' && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  return parse(await fetch(`/api/v1/designkit${path}`, {
    cache: 'no-store', ...options, headers, body,
  }));
}

function updateDkPill() {
  const pill = document.getElementById('dk-cli-pill');
  const text = document.getElementById('dk-cli-pill-text');
  if (!pill || !text) return;
  const s = S.dk.status;
  if (s && s.connected) {
    const name = (s.user && s.user.screen_name) || '已连接';
    pill.classList.add('connected');
    pill.classList.remove('off');
    text.textContent = `DesignKit · ${name}`;
    pill.title = `${name} · ${s.user && s.user.coins != null ? `${s.user.coins} 美豆` : '可用'} · CLI ${s.version || '—'}`;
  } else {
    pill.classList.remove('connected');
    pill.classList.add('off');
    text.textContent = 'DesignKit 未连接';
    pill.title = '点击进入设计任务页，按提示连接 CLI';
  }
}

async function loadDkStatus(refresh = false) {
  const data = await dk(`/status${refresh ? '?refresh=1' : ''}`);
  S.dk.status = data;
  updateDkPill();
  renderRail();
  renderHomeRecent();
  return data;
}

async function loadDkRooms(refresh = false) {
  const data = await dk(`/rooms${refresh ? '?refresh=1' : ''}`);
  S.dk.rooms = data.rooms || [];
  renderHomeRecent();
  return data;
}

async function loadDkDetail(roomId, refresh = false) {
  if (!roomId) return null;
  const data = await dk(`/room?room_id=${encodeURIComponent(roomId)}${refresh ? '&refresh=1' : ''}`);
  S.dk.detail = data;
  S.dk.selected = roomId;
  return data;
}

async function openDesignKit() {
  if (S.dk.mode === 'new' && S.dk.dkProduct == null && S.productId) S.dk.dkProduct = Number(S.productId);
  S.dk.error = '';
  const needStatus = !S.dk.status;
  const connected = S.dk.status && S.dk.status.connected;
  const needRooms = connected && !S.dk.rooms.length;
  const needDetail = S.dk.mode === 'detail' && S.dk.selected
    && (!S.dk.detail || S.dk.detail.room_id !== S.dk.selected);
  const needProducts = S.dk.mode === 'new' && !S.products.length;
  if (!needStatus && !needRooms && !needDetail && !needProducts) {
    renderDesignKit();
    return;
  }
  S.dk.loading = true;
  renderDesignKit();
  try {
    if (needStatus) await loadDkStatus();
    if (S.dk.status && S.dk.status.connected) {
      if (needRooms || !S.dk.rooms.length) await loadDkRooms();
      if (needDetail || (S.dk.mode === 'detail' && S.dk.selected && !S.dk.detail)) await loadDkDetail(S.dk.selected);
    }
    if (needProducts) await ensureProducts().catch(() => {});
  } catch (err) {
    S.dk.error = `${err.message}${err.hint ? ` · ${err.hint}` : ''}`;
  } finally {
    S.dk.loading = false;
    renderDesignKit();
  }
}

function dkDate(value) {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' });
}

function dkSideHTML() {
  const s = S.dk.status;
  const connected = s && s.connected;
  const user = (s && s.user) || {};
  const rooms = S.dk.rooms || [];
  return `<aside class="dk-dk-side">
    <div class="dk-queue-head"><b>DesignKit 任务</b>
      <button class="dk-icon-btn" id="dk-dk-refresh" type="button" title="刷新连接与任务">${icon('refresh')}</button>
    </div>
    <div class="dk-dk-account ${connected ? '' : 'off'}">
      <span class="avatar">${connected && user.avatar ? `<img src="${esc(user.avatar)}" alt="" referrerpolicy="no-referrer" />` : icon('user')}</span>
      <div class="who"><b>${esc(connected ? (user.screen_name || 'DesignKit 用户') : '未连接')}</b>
        <small>${connected ? `VIP ${esc(user.vip_level || '—')} · ${esc(user.coins != null ? user.coins : '—')} 美豆` : '需要先完成 CLI 授权'}</small>
      </div>
      <span class="dk-tag ${connected ? 'ok' : 'todo'}">${connected ? '已连接' : '未连接'}</span>
    </div>
    ${connected ? '' : `<div class="dk-dk-auth">在终端执行 <code>designkit auth login</code>，完成后点右上角刷新。工作台不保存 Access Key。</div>`}
    <div class="dk-dk-list-head"><span>最近任务</span><small>${rooms.length ? `${rooms.length} 个房间` : '按 CLI 历史读取'}</small></div>
    <div class="dk-dk-list">
      ${rooms.length ? rooms.map((room) => {
        const active = S.dk.selected === room.room_id;
        return `<button class="dk-dk-room ${active ? 'active' : ''}" data-dk-room="${esc(room.room_id)}" type="button">
          <span class="thumb">${room.cover ? `<img src="${esc(room.cover)}" alt="" loading="lazy" referrerpolicy="no-referrer" />` : icon('spark')}</span>
          <span class="txt"><b>${esc(room.title)}</b>
            <small>${esc(dkDate(room.created_at))} · ${esc(room.output_count || 0)} 张（最近）</small>
          </span>
          <span class="dk-tag ${room.status === 'waiting' ? 'ext' : room.status === 'has_artifacts' ? 'ok' : ''}">${room.status === 'waiting' ? '待回复' : room.status === 'has_artifacts' ? '有产物' : '待生成'}</span>
        </button>`;
      }).join('') : `<div class="dk-dk-empty">${connected ? '还没有 DesignKit 任务。新建一个，或先在网页端生成。' : '连接后，这里会列出 CLI 历史里的任务。'}</div>`}
    </div>
    <div class="dk-dk-side-action">
      <button class="dk-primary" data-dk-mode="${S.dk.mode === 'new' ? 'rooms' : 'new'}" type="button">${S.dk.mode === 'new' ? '返回任务列表' : '新建任务'}</button>
      <a class="dk-action-hint" href="https://www.designkit.cn/" target="_blank" rel="noopener">打开 DesignKit 网页 ↗</a>
    </div>
  </aside>`;
}

function dkWelcomeHTML() {
  const connected = S.dk.status && S.dk.status.connected;
  const rooms = S.dk.rooms || [];
  const rows = [
    ['连接状态 / 账户额度', '已接入', 'ok'],
    ['最近任务 / 详情 / 自动轮询 / 下载', '已接入', 'ok'],
    ['新建任务 / 回复问询', '已接入（发送需确认点数）', 'ok'],
    ['附件：图片 20 / 视频 1 / 文档 3（合计 22，含直链）', '已接入', 'ok'],
    ['回复追加附件 / PPTX 导出 / 充值续跑', '已接入', 'ok'],
    ['登录 / 登出 / 客服反馈', '留在 CLI 终端（涉及凭据与本机窗口，不放进工作台）', 'ext'],
    ['单点工具 API', 'CLI 是 Team Agent，无逐项 API；页面用任务提示词接入', 'ext'],
    ['视频生成', '取决于 Team Agent；本工作台不担保结果', 'ext'],
  ];
  return `<div class="dk-dk-welcome">
    <span class="welcome-icon">${icon('spark')}</span>
    <h2>DesignKit 任务，接进同一条生产线上</h2>
    <p>CLI 负责建房间、发任务、接问询和下载产物；本地 m5/m6 仍负责 QA、图组、视频回传。两边不互相伪造结果。</p>
    <div class="dk-dk-stats">
      <div><b>${connected ? '已连接' : '未连接'}</b><small>CLI ${esc((S.dk.status && S.dk.status.version) || '—')}</small></div>
      <div><b>${rooms.length}</b><small>最近任务</small></div>
      <div><b>${rooms.reduce((n, room) => n + Number(room.output_count || 0), 0)}</b><small>最近任务产物</small></div>
    </div>
    <div class="dk-dk-cap">
      <div class="dk-subhead"><h3>能力接入清单</h3><span>按 CLI 实际能力，不含未验证接口</span></div>
      ${rows.map(([name, value, cls]) => `<div class="dk-dk-cap-row"><span>${esc(name)}</span><span class="dk-tag ${cls}">${esc(value)}</span></div>`).join('')}
    </div>
    <div class="dk-dk-welcome-actions">
      <button class="dk-primary" data-dk-mode="new" type="button">新建 DesignKit 任务</button>
      <a class="dk-ext" href="https://www.designkit.cn/" target="_blank" rel="noopener">打开网页版 ↗</a>
    </div>
  </div>`;
}

function dkArtifactsHTML(artifacts) {
  if (!artifacts.length) return '<div class="dk-empty">这个任务还没有产物。发送任务后，完成再刷新。</div>';
  return `<div class="dk-dk-artifacts">${artifacts.map((a) => {
    const image = /^image/i.test(a.type || '') || /\.(jpe?g|png|webp|gif)(\?|$)/i.test(a.url || '');
    return `<button class="dk-dk-artifact" ${image ? `data-zoom="${esc(a.url)}"` : `data-dk-external="${esc(a.url)}"`} type="button">
      ${image ? `<img src="${esc(a.cover || a.url)}" alt="DesignKit 产物" loading="lazy" referrerpolicy="no-referrer" />` : `<span class="movie">${icon('video')}</span>`}
      <span class="meta">${esc(a.width || '—')}×${esc(a.height || '—')}${a.size ? ` · ${Math.round(a.size / 1024)}KB` : ''}</span>
    </button>`;
  }).join('')}</div>`;
}

function dkKindLabel(kind) {
  return kind === 'video' ? '视频' : kind === 'file' ? '文档' : '图片';
}

function dkUploadChipsHTML(uploads, target) {
  return (uploads || []).map((u) => `<span class="dk-dk-file-chip"><i>${dkKindLabel(u.kind)}</i><span>${esc(u.name)}</span><button data-dk-unlink="${esc(u.token)}" data-dk-target="${esc(target)}" type="button" aria-label="移除">×</button></span>`).join('');
}

function dkUrlsFrom(text) {
  return String(text || '').split(/[\n,]+/).map((item) => item.trim()).filter(Boolean);
}

function dkRechargeInfo(detail) {
  const next = detail && detail.next_action;
  if (!next) return null;
  const data = next.data && typeof next.data === 'object' ? next.data : next;
  const action = String(next.action || next.type || next.status || '');
  const needed = !!next.recharge_required || /recharge/i.test(action) || String(next.reason || '').includes('recharge');
  if (!needed) return null;
  const taskId = data.task_id || next.task_id || detail.task_id || '';
  const seq = Number(data.after_seq ?? next.after_seq ?? detail.max_seq ?? 0);
  if (!taskId) return null;
  return { task_id: taskId, after_seq: Number.isFinite(seq) ? seq : 0 };
}

function dkPptxHTML(detail) {
  if (!detail || !detail.is_complete) return '';
  const hasPpt = !!detail.has_ppt || (detail.artifacts || []).some((a) => /ppt|slide/i.test(a.type || '') || /\.pptx?(\?|$)/i.test(a.url || ''));
  if (!hasPpt) return '';
  const files = S.dk.pptxFiles || [];
  return `<div class="dk-dk-export">
    <div class="dk-dk-export-row">
      <div><b>导出 PPTX</b><small>CLI 支持 display / editable；只对含已完成 PPT 产物的房间显示。</small></div>
      <div class="dk-dk-export-actions">
        <button class="dk-tiny" data-dk-pptx="display" type="button" ${S.dk.busyPptx ? 'disabled' : ''}>显示版</button>
        <button class="dk-tiny" data-dk-pptx="editable" type="button" ${S.dk.busyPptx ? 'disabled' : ''}>可编辑版</button>
      </div>
    </div>
    ${files.length ? `<div class="dk-dk-files">${files.map((f) => `<a class="dk-file" href="${esc(f.url)}" target="_blank" rel="noopener" download>
      ${icon('download')}<span>${esc(f.name)}</span><small>${Math.round(Number(f.size || 0) / 1024)}KB · ${esc(f.mode === 'editable' ? '可编辑' : '显示版')}</small>
    </a>`).join('')}</div>` : ''}
  </div>`;
}

function dkFilesHTML() {
  if (!S.dk.files.length) return '';
  return `<div class="dk-dk-files"><b>已下载到本地</b>
    ${S.dk.files.map((f) => `<a class="dk-file" href="${esc(f.url)}" target="_blank" rel="noopener" download>
      ${icon('download')}<span>${esc(f.name)}</span><small>${Math.round(Number(f.size || 0) / 1024)}KB</small>
    </a>`).join('')}
  </div>`;
}

function dkPendingHTML(pending) {
  if (!pending) return '';
  return `<div class="dk-dk-pending">
    <div class="dk-sec-title">DesignKit 正在等你回复 <span class="dk-tag ext">待回复</span></div>
    <p>${esc(pending.question)}</p>
    <form id="dk-dk-reply-form">
      ${pending.options.length ? `<div class="dk-dk-options">${pending.options.map((o) => `<label><input type="radio" name="dk-option" value="${esc(o.id)}" /> ${esc(o.label)}</label>`).join('')}</div>` : ''}
      <textarea id="dk-dk-reply-text" rows="2" placeholder="补充你的回答（可留空只选一个选项）">${esc(S.dk.replyDraft)}</textarea>
      <details class="dk-adv dk-dk-reply-attach">
        <summary>＋ 附加素材（可选：图片 / 视频 / 文档 / 直链）</summary>
        <div class="dk-dk-upload-row">
          <label class="dk-dk-file-btn" for="dk-dk-reply-files">＋ 添加本地素材</label>
          <input id="dk-dk-reply-files" type="file" accept=".jpg,.jpeg,.png,.mp4,.mov,.pdf,.xls,.xlsx,.doc,.docx,.txt,.ppt,.pptx,.mp3,.wav,.csv,.md" multiple hidden />
          ${dkUploadChipsHTML(S.dk.replyUploads, 'reply')}
        </div>
        <textarea id="dk-dk-reply-urls" rows="2" placeholder="素材直链，每行一个（.jpg/.png/.mp4/.pdf 等）">${esc(S.dk.replyUrlsText)}</textarea>
        <div class="dk-dk-attach-note">回复上限：图片 10（带视频时 9）/ 视频 1 / 文档 1，合计 11；PPTX 直链不支持，请走本地文件。</div>
      </details>
      <div class="dk-actions-row">
        <button class="dk-primary" type="submit">回复并继续</button>
        <span class="dk-action-hint" style="text-align:left;margin:0">回复会继续同一个任务；实际扣费以 DesignKit 账单为准。</span>
      </div>
    </form>
  </div>`;
}

function dkChatHTML(messages) {
  if (!messages.length) return '';
  return `<details class="dk-adv dk-dk-chat"><summary>对话记录（${messages.length} 条）</summary>
    <div class="dk-chat-list">${messages.map((m) => `<div class="dk-chat-row ${m.role === 'user' ? 'user' : ''}">
      <span class="role">${m.role === 'user' ? '我' : 'DesignKit'}</span>
      <div class="bubble">${esc(m.content)}${m.media && m.media.length ? `<div class="dk-chat-media">${m.media.slice(0, 4).map((x) => `<button data-zoom="${esc(x.url)}" type="button"><img src="${esc(x.cover || x.url)}" alt="" referrerpolicy="no-referrer" /></button>`).join('')}</div>` : ''}</div>
    </div>`).join('')}</div>
  </details>`;
}

function dkDetailHTML() {
  const p = S.dk.detail;
  if (!p) return '<div class="dk-empty">正在读取任务详情…</div>';
  const state = p.status === 'done' ? 'ok' : p.status === 'waiting' ? 'ext' : '';
  const stateText = p.status === 'done' ? '已完成' : p.status === 'waiting' ? '待回复' : '执行中';
  const recharge = dkRechargeInfo(p);
  return `<div class="dk-dk-detail">
    <div class="dk-dk-detail-head">
      <div class="title"><h2>${esc(p.title)}</h2>
        <p>${esc(p.room_id)}${p.task_id ? ` · task ${esc(p.task_id.slice(0, 18))}…` : ''}</p></div>
      <div class="actions">
        <span class="dk-tag ${state}">${stateText}</span>
        <button class="dk-tiny" id="dk-dk-room-refresh" type="button">刷新详情</button>
        ${p.is_complete ? '' : `<button class="dk-tiny" id="dk-dk-auto" type="button">${S.dk.auto ? '停止自动刷新' : '自动刷新'}</button>`}
        <button class="dk-tiny" id="dk-dk-download" type="button" ${p.artifacts.length ? '' : 'disabled'}>${icon('download')} 下载产物</button>
        <a class="dk-tiny" href="https://www.designkit.cn/" target="_blank" rel="noopener">网页打开 ↗</a>
      </div>
    </div>
    <div class="dk-dk-meta">
      <span>${p.is_complete ? '任务已完成' : '任务进行中'}</span><span>${p.artifacts.length} 张产物</span><span>${p.messages.length} 条记录</span>
      <button class="dk-tiny" data-copy-room="${esc(p.room_id)}" type="button">复制 room_id</button>
    </div>
    ${recharge ? `<div class="dk-dk-recharge"><div><b>任务因额度中断</b><small>充值后从 after_seq ${esc(recharge.after_seq)} 继续同一个任务；不会重跑已完成的步骤。</small></div><button class="dk-primary" id="dk-dk-resume" type="button" data-task-id="${esc(recharge.task_id)}" data-after-seq="${esc(recharge.after_seq)}">我已充值，继续任务</button></div>` : ''}
    ${dkPptxHTML(p)}
    ${dkPendingHTML(p.pending)}
    <div class="dk-subhead"><h3>产物</h3><span>来自 DesignKit 任务，不自动进本地商品档案</span><span class="spacer"></span>${p.artifacts.length ? `<span class="dk-tag ok">${p.artifacts.length} 张</span>` : ''}</div>
    ${dkArtifactsHTML(p.artifacts)}
    ${dkFilesHTML()}
    ${dkChatHTML(p.messages)}
    <div class="dk-panel-note">产物是外部生成图/视频：下载后回填商品档案或图组时，要标清来源并重新走本地 QA；不要直接把外部图当自有实拍或 ready 资产。</div>
  </div>`;
}

function dkPromptForPreset(key) {
  const preset = DK_PRESETS[key] || DK_PRESETS['product-kit'];
  if (S.brief && String(S.brief.product_id) === String(S.dk.dkProduct)) return composeDkPrompt(S.brief, key);
  const product = S.products.find((p) => String(p.id) === String(S.dk.dkProduct));
  return preset.prompt.replace('{product}', product ? `「${product.title}」` : '（未关联商品）');
}

function dkProductOptions(query = '') {
  const q = String(query || '').trim().toLowerCase();
  const selected = S.products.find((p) => String(p.id) === String(S.dk.dkProduct));
  let list = S.products.filter((p) => !q || `#${p.id} ${p.title || ''}`.toLowerCase().includes(q));
  if (selected && !list.includes(selected)) list = [selected, ...list];
  return `<option value="">不关联商品</option>${list
    .map((p) => `<option value="${esc(p.id)}" ${String(p.id) === String(S.dk.dkProduct) ? 'selected' : ''}>#${esc(p.id)} · ${esc(p.title)}</option>`).join('')}`;
}

function renderDkProductSelect() {
  const sel = qs('#dk-dk-product');
  if (!sel) return;
  sel.innerHTML = dkProductOptions(S.dk.productQuery);
}

function dkNewHTML() {
  const connected = S.dk.status && S.dk.status.connected;
  const preset = S.dk.preset || 'product-kit';
  const prompt = S.dk.draft || dkPromptForPreset(preset);
  const picked = S.dk.dkProduct
    ? (S.products.find((p) => String(p.id) === String(S.dk.dkProduct)) || currentProduct())
    : null;
  const brief = S.brief && picked && Number(S.brief.product_id) === Number(S.dk.dkProduct) ? S.brief : null;
  return `<div class="dk-dk-new">
    <div class="dk-canvas-head"><div><h2>新建 DesignKit 任务</h2><p>建房间并发送给 Team Agent；产物完成后回到这里下载，再走本地 QA。</p></div>
      <div class="right"><span class="dk-tag ${connected ? 'ok' : 'todo'}">${connected ? 'CLI 已连接' : 'CLI 未连接'}</span></div>
    </div>
    ${connected ? '' : `<div class="dk-panel-note danger">CLI 未连接：先在终端执行 <code>designkit auth login</code>，再刷新本页。</div>`}
    <div class="dk-dk-form">
      <div class="dk-sec-title">任务类型</div>
      <div class="dk-dk-presets">${Object.entries(DK_PRESETS).map(([key, item]) => `<button class="dk-dk-preset ${preset === key ? 'on' : ''}" data-dk-preset="${esc(key)}" type="button">${icon(item.icon)}<span>${esc(item.label)}</span></button>`).join('')}</div>
      <div class="dk-sec-title" style="margin-top:16px"><span class="dk-step-no">01</span>选商品 <span class="hint">同步会写进提示词，并加 2 张商品图附件</span></div>
      <div class="dk-dk-product-row">
        <input id="dk-dk-product-q" value="${esc(S.dk.productQuery)}" placeholder="搜索 #编号 / 商品名" />
        <select id="dk-dk-product">${dkProductOptions(S.dk.productQuery)}</select>
      </div>
      <div class="dk-pick-actions">
        <button class="dk-tiny" data-pick-product="dk" type="button">从商品档案选择</button>
        <button class="dk-tiny primary" data-sync-product="${picked ? esc(picked.id) : ''}" data-sync-target="dk" type="button" ${picked ? '' : 'disabled'}>${brief ? '重新同步档案' : '一键同步档案'}</button>
      </div>
      ${brief ? `<div class="dk-dk-brief">
        <b>已同步 #${esc(brief.product_id)}</b>
        <span>${esc(brief.counts.facts)} 项事实 · ${esc(brief.counts.selling_points)} 卖点 · ${esc(brief.counts.images)} 图</span>
        ${brief.missing.length ? `<span class="miss">缺 ${esc(brief.missing.map((m) => m.label).join('、'))}</span>` : '<span class="ok">核心字段齐全</span>'}
      </div>` : ''}
      <div class="dk-sec-title" style="margin-top:16px">任务描述 <span class="hint">写商品、平台、产出要求</span></div>
      <textarea id="dk-dk-draft" class="dk-dk-draft" rows="6" placeholder="写清要生成什么、平台、比例、语言，以及不能改的结构">${esc(prompt)}</textarea>
      <div class="dk-dk-upload-row">
        <label class="dk-dk-file-btn" for="dk-dk-files">＋ 添加素材（图片 / 视频 / 文档）</label>
        <input id="dk-dk-files" type="file" accept=".jpg,.jpeg,.png,.mp4,.mov,.pdf,.xls,.xlsx,.doc,.docx,.txt,.ppt,.pptx,.mp3,.wav,.csv,.md" hidden multiple />
        ${dkUploadChipsHTML(S.dk.uploads, 'task')}
      </div>
      <textarea id="dk-dk-urls" class="dk-dk-urls" rows="2" placeholder="可选：素材直链，每行一个（.jpg/.png/.mp4/.pdf 等；无需先上传）">${esc(S.dk.urlsText)}</textarea>
      <div class="dk-dk-attach-note">附件合计最多 22 个：图片最多 20 / 视频 1 / 文档 3；直链也计入总数。图片 ≤20MB，视频/音频 ≤500MB，文档 ≤50MB。</div>
      <label class="dk-dk-confirm"><input id="dk-dk-confirm" type="checkbox" ${S.dk.confirmation ? 'checked' : ''} /> 我确认发送会创建 DesignKit 任务，并按 DesignKit 实际账单扣美豆</label>
      <div class="dk-actions-row">
        <button class="dk-secondary" id="dk-dk-create" data-send="0" type="button" ${connected && !S.dk.busy ? '' : 'disabled'}>仅建房间（不发送）</button>
        <button class="dk-primary solid" id="dk-dk-send" data-send="1" type="button" ${connected && !S.dk.busy ? '' : 'disabled'}>${S.dk.busy ? '提交中…' : '发送任务'}</button>
      </div>
      <div class="dk-action-hint" style="text-align:left">工作台不预估美豆；具体消耗以 DesignKit 账单为准。素材只作为本次任务附件，不写进商品档案。</div>
    </div>
  </div>`;
}

function renderDesignKit() {
  if (!viewDkEl) return;
  const connected = S.dk.status && S.dk.status.connected;
  const main = S.dk.error
    ? `<div class="dk-dk-welcome"><span class="welcome-icon bad">!</span><h2>DesignKit 读取失败</h2><p>${esc(S.dk.error)}</p><div class="dk-dk-welcome-actions"><button class="dk-primary" id="dk-dk-refresh" type="button">重试</button></div></div>`
    : S.dk.loading && !S.dk.status
      ? '<div class="dk-empty" style="margin:34px">正在检查 DesignKit CLI…</div>'
      : S.dk.mode === 'new'
        ? dkNewHTML()
        : S.dk.mode === 'detail' && S.dk.detail
          ? dkDetailHTML()
          : dkWelcomeHTML();
  viewDkEl.innerHTML = `<div class="dk-dk-work">
    ${dkSideHTML()}
    <section class="dk-dk-canvas">${main}</section>
  </div>`;
  updateDkPill();
}

async function jumpDkRoom(roomId) {
  S.dk.selected = roomId;
  S.dk.mode = 'detail';
  S.dk.detail = null;
  S.dk.files = [];
  S.dk.pptxFiles = [];
  go('designkit');
}

async function refreshDkAll() {
  try {
    await loadDkStatus(true);
    if (S.dk.status && S.dk.status.connected) await loadDkRooms(true);
    if (S.dk.mode === 'detail' && S.dk.selected) await loadDkDetail(S.dk.selected, true);
    renderDesignKit();
    toast('DesignKit 状态已刷新', 'ok');
  } catch (err) {
    S.dk.error = `${err.message}${err.hint ? ` · ${err.hint}` : ''}`;
    renderDesignKit();
  }
}

function stopDkAuto() {
  if (dkAutoTimer) { clearInterval(dkAutoTimer); dkAutoTimer = null; }
  S.dk.auto = false;
}

function toggleDkAuto() {
  if (S.dk.auto) { stopDkAuto(); renderDesignKit(); return; }
  if (!S.dk.selected || S.dk.mode !== 'detail') return;
  S.dk.auto = true;
  dkAutoTimer = setInterval(async () => {
    if (routeOf() !== 'designkit' || S.dk.mode !== 'detail' || !S.dk.selected) { stopDkAuto(); return; }
    try {
      await loadDkDetail(S.dk.selected, true);
      if (S.dk.detail && S.dk.detail.is_complete) stopDkAuto();
      renderDesignKit();
    } catch (err) {
      stopDkAuto();
      toast(`自动刷新已停止：${err.message}`, 'warn');
      renderDesignKit();
    }
  }, 8000);
  renderDesignKit();
}

const DK_IMAGE_EXT = new Set(['.jpg', '.jpeg', '.png']);
const DK_VIDEO_EXT = new Set(['.mp4', '.mov']);
const DK_FILE_EXT = new Set(['.xls', '.xlsx', '.doc', '.docx', '.txt', '.pdf', '.ppt', '.pptx', '.mp3', '.wav', '.csv', '.md']);

function dkFileKind(name) {
  const ext = (String(name || '').match(/\.[^.]+$/)?.[0] || '').toLowerCase();
  if (DK_IMAGE_EXT.has(ext)) return 'image';
  if (DK_VIDEO_EXT.has(ext)) return 'video';
  if (DK_FILE_EXT.has(ext)) return 'file';
  return '';
}

async function uploadDkFiles(files, target = 'task') {
  if (!files || !files.length) return;
  const key = target === 'reply' ? 'replyUploads' : 'uploads';
  const incoming = Array.from(files);
  const bad = incoming.filter((f) => !dkFileKind(f.name));
  if (bad.length) return toast(`CLI 不接受：${bad.map((f) => f.name).join('、')}。图片只收 jpg/png，视频 mp4/mov。`, 'warn');
  const totalCap = target === 'reply' ? 11 : 22;
  const current = S.dk[key];
  const counts = { image: 0, video: 0, file: 0 };
  [...current, ...incoming.map((f) => ({ kind: dkFileKind(f.name) }))].forEach((f) => { counts[f.kind] = (counts[f.kind] || 0) + 1; });
  const imageCap = target === 'reply' ? (counts.video ? 9 : 10) : 20;
  const caps = { image: imageCap, video: 1, file: target === 'reply' ? 1 : 3 };
  const room = totalCap - current.length;
  if (room <= 0) return toast(`附件已达 ${totalCap} 个，先移除再添加`, 'warn');
  if (counts.image + counts.video + counts.file > totalCap) return toast(`附件合计最多 ${totalCap} 个（含已添加），先删再传`, 'warn');
  const over = Object.keys(caps).find((k) => counts[k] > caps[k]);
  if (over) return toast(`${dkKindLabel(over)}最多 ${caps[over]} 个（含已添加），先删再传`, 'warn');
  const fd = new FormData();
  incoming.slice(0, room).forEach((f) => fd.append('files', f));
  try {
    const data = await dk('/upload', { method: 'POST', body: fd });
    S.dk[key] = [...S.dk[key], ...(data.files || [])].slice(0, 22);
    const kinds = (data.files || []).reduce((map, f) => { map[f.kind] = (map[f.kind] || 0) + 1; return map; }, {});
    toast(`已添加 ${data.files.length} 个素材${Object.keys(kinds).length ? `（${Object.entries(kinds).map(([k, n]) => `${dkKindLabel(k)} ${n}`).join(' / ')}）` : ''}`, 'ok');
    renderDesignKit();
  } catch (err) { toast(err.message, 'bad'); }
}

async function createDkTask(send) {
  if (S.dk.busy) return;
  const promptEl = qs('#dk-dk-draft');
  const prompt = promptEl ? promptEl.value.trim() : S.dk.draft.trim();
  const urlsEl = qs('#dk-dk-urls');
  const urlsText = urlsEl ? urlsEl.value : S.dk.urlsText;
  if (prompt.length < 6) return toast('任务描述太短，写清商品和产出要求', 'warn');
  if (send && !qs('#dk-dk-confirm').checked) return toast('发送前先勾选扣费确认', 'warn');
  S.dk.busy = true;
  S.dk.draft = prompt;
  S.dk.urlsText = urlsText;
  S.dk.confirmation = !!(qs('#dk-dk-confirm') && qs('#dk-dk-confirm').checked);
  renderDesignKit();
  try {
    const result = await dk('/task', {
      method: 'POST',
      body: {
        prompt, send, confirm_points: send,
        input_tokens: S.dk.uploads.map((u) => u.token),
        urls: dkUrlsFrom(urlsText),
      },
    });
    toast(result.message || (send ? '任务已发送' : '房间已建'), 'ok');
    S.dk.selected = result.room_id;
    S.dk.mode = 'detail';
    S.dk.detail = null;
    S.dk.files = [];
    S.dk.pptxFiles = [];
    S.dk.uploads = [];
    S.dk.urlsText = '';
    S.dk.draft = '';
    await loadDkRooms(true).catch(() => {});
    await loadDkDetail(result.room_id, true).catch(() => {});
    renderDesignKit();
  } catch (err) {
    toast(`${err.message}${err.hint ? `（${err.hint}）` : ''}`, 'bad');
    if (err.detail && err.detail.room_id) {
      S.dk.selected = err.detail.room_id;
      S.dk.mode = 'detail';
    }
      renderDesignKit();
  } finally {
    S.dk.busy = false;
    if (S.dk.mode === 'detail') renderDesignKit();
  }
}

async function downloadDkRoom() {
  if (!S.dk.detail) return;
  const btn = qs('#dk-dk-download');
  if (btn) { btn.disabled = true; btn.textContent = '下载中…'; }
  try {
    const data = await dk('/download', { method: 'POST', body: { room_id: S.dk.detail.room_id } });
    S.dk.files = data.files || [];
    toast(`已下载 ${S.dk.files.length} 个产物到本地`, 'ok');
    renderDesignKit();
  } catch (err) {
    toast(`${err.message}${err.hint ? `（${err.hint}）` : ''}`, 'bad');
    if (btn) { btn.disabled = false; btn.textContent = '下载产物'; }
  }
}

async function exportDkPptx(mode) {
  if (!S.dk.detail || !S.dk.detail.is_complete || S.dk.busyPptx) return;
  S.dk.busyPptx = true;
  renderDesignKit();
  try {
    const data = await dk('/export_pptx', { method: 'POST', body: { room_id: S.dk.detail.room_id, mode } });
    S.dk.pptxFiles = [...S.dk.pptxFiles.filter((f) => f.mode !== mode), ...(data.files || [])];
    toast(`已导出 ${mode === 'editable' ? '可编辑版' : '显示版'} PPTX`, 'ok');
  } catch (err) {
    toast(`${err.message}${err.hint ? `（${err.hint}）` : ''}`, 'bad');
  } finally {
    S.dk.busyPptx = false;
    renderDesignKit();
  }
}

async function resumeDkRoom(btn) {
  if (!S.dk.detail || !btn) return;
  const taskId = btn.dataset.taskId;
  const afterSeq = Number(btn.dataset.afterSeq);
  if (!taskId || !Number.isFinite(afterSeq)) return toast('充值续跑信息不完整，先刷新详情', 'warn');
  btn.disabled = true;
  btn.textContent = '继续中…';
  try {
    await dk('/resume', { method: 'POST', body: {
      room_id: S.dk.detail.room_id, task_id: taskId, after_seq: afterSeq, reason: 'recharge',
    } });
    toast('已续跑，DesignKit 继续执行', 'ok');
    await loadDkDetail(S.dk.detail.room_id, true);
    await loadDkRooms(true).catch(() => {});
    renderDesignKit();
  } catch (err) {
    btn.disabled = false;
    btn.textContent = '我已充值，继续任务';
    toast(`${err.message}${err.hint ? `（${err.hint}）` : ''}`, 'bad');
  }
}

async function replyDkRoom() {
  if (!S.dk.detail || !S.dk.detail.pending) return;
  const p = S.dk.detail.pending;
  const prompt = (qs('#dk-dk-reply-text') && qs('#dk-dk-reply-text').value.trim()) || '';
  const urlsText = (qs('#dk-dk-reply-urls') && qs('#dk-dk-reply-urls').value) || '';
  S.dk.replyDraft = prompt;
  S.dk.replyUrlsText = urlsText;
  const checked = qs('input[name="dk-option"]:checked');
  const ids = checked ? [[checked.value]] : [];
  if (!prompt && !ids.length) return toast('写一段回答或选一个选项', 'warn');
  try {
    await dk('/reply', { method: 'POST', body: {
      room_id: S.dk.detail.room_id, prompt, last_request_id: p.block_id, task_id: p.task_id, select_option_ids: ids,
      input_tokens: S.dk.replyUploads.map((u) => u.token),
      urls: dkUrlsFrom(urlsText),
    } });
    toast('已回复，DesignKit 继续执行', 'ok');
    S.dk.replyUploads = [];
    S.dk.replyDraft = '';
    S.dk.replyUrlsText = '';
    await loadDkDetail(S.dk.detail.room_id, true);
    await loadDkRooms(true).catch(() => {});
    renderDesignKit();
  } catch (err) { toast(`${err.message}${err.hint ? `（${err.hint}）` : ''}`, 'bad'); }
}


function handleDkClick(ev) {
  if (handlePickSync(ev)) return;
  const modeNode = ev.target.closest('[data-dk-mode]');
  if (modeNode) {
    const mode = modeNode.dataset.dkMode;
    S.dk.mode = mode;
    if (mode === 'new') {
      if (routeOf() === 'designkit-new') renderDesignKit(); else go('designkit-new');
    } else {
      if (!S.dk.selected) S.dk.detail = null;
      if (routeOf() === 'designkit') renderDesignKit(); else go('designkit');
    }
    return;
  }
  if (ev.target.closest('#dk-dk-refresh')) { refreshDkAll(); return; }
  if (ev.target.closest('#dk-dk-auto')) { toggleDkAuto(); return; }
  if (ev.target.closest('#dk-dk-resume')) { resumeDkRoom(ev.target.closest('#dk-dk-resume')); return; }
  if (ev.target.closest('[data-dk-pptx]')) { exportDkPptx(ev.target.closest('[data-dk-pptx]').dataset.dkPptx); return; }
  if (ev.target.closest('#dk-dk-room-refresh')) {
    if (!S.dk.selected) return;
    loadDkDetail(S.dk.selected, true).then(() => { renderDesignKit(); toast('任务详情已刷新', 'ok'); }).catch((e) => toast(e.message, 'bad'));
    return;
  }
  if (ev.target.closest('#dk-dk-download')) { downloadDkRoom(); return; }
  const sendBtn = ev.target.closest('[data-send]');
  if (sendBtn) { createDkTask(sendBtn.dataset.send === '1'); return; }
  const room = ev.target.closest('[data-dk-room]');
  if (room) { jumpDkRoom(room.dataset.dkRoom); return; }
  const preset = ev.target.closest('[data-dk-preset]');
  if (preset) {
    const oldKey = S.dk.preset;
    const oldTemplate = oldKey ? dkPromptForPreset(oldKey) : '';
    const typed = (qs('#dk-dk-draft') && qs('#dk-dk-draft').value) || S.dk.draft || '';
    S.dk.preset = preset.dataset.dkPreset;
    S.dk.draft = (!typed.trim() || typed === oldTemplate) ? dkPromptForPreset(S.dk.preset) : typed;
    renderDesignKit();
    return;
  }
  const unlink = ev.target.closest('[data-dk-unlink]');
  if (unlink) {
    const key = unlink.dataset.dkTarget === 'reply' ? 'replyUploads' : 'uploads';
    S.dk[key] = S.dk[key].filter((u) => u.token !== unlink.dataset.dkUnlink);
    renderDesignKit();
    return;
  }
  const copy = ev.target.closest('[data-copy-room]');
  if (copy) {
    if (navigator.clipboard) navigator.clipboard.writeText(copy.dataset.copyRoom).then(() => toast('room_id 已复制', 'ok')).catch(() => {});
    return;
  }
  const external = ev.target.closest('[data-dk-external]');
  if (external) { window.open(external.dataset.dkExternal, '_blank', 'noopener'); return; }
  const zoom = ev.target.closest('[data-zoom]');
  if (zoom && !ev.target.closest('a')) { openLightbox(zoom.dataset.zoom); return; }
}

function handleDkInput(ev) {
  if (ev.target.id === 'dk-dk-draft') { S.dk.draft = ev.target.value; return; }
  if (ev.target.id === 'dk-dk-urls') { S.dk.urlsText = ev.target.value; return; }
  if (ev.target.id === 'dk-dk-reply-text') { S.dk.replyDraft = ev.target.value; return; }
  if (ev.target.id === 'dk-dk-reply-urls') { S.dk.replyUrlsText = ev.target.value; return; }
  if (ev.target.id === 'dk-dk-product-q') {
    S.dk.productQuery = ev.target.value.trim();
    renderDkProductSelect();
  }
}

function handleDkChange(ev) {
  if (ev.target.id === 'dk-dk-confirm') { S.dk.confirmation = ev.target.checked; return; }
  if (ev.target.id === 'dk-dk-product') {
    const prev = S.dk.dkProduct;
    const oldPrompt = dkPromptForPreset(S.dk.preset || 'product-kit');
    S.dk.dkProduct = ev.target.value ? Number(ev.target.value) : null;
    const changed = String(prev) !== String(S.dk.dkProduct);
    if (changed) clearSyncedNote();
    if (S.dk.dkProduct) S.productId = S.dk.dkProduct;
    const typed = (qs('#dk-dk-draft') && qs('#dk-dk-draft').value) || S.dk.draft || '';
    const wasAuto = typed.trim() && (typed === S.dk.autoDraft || typed === oldPrompt);
    const brief = S.brief && String(S.brief.product_id) === String(S.dk.dkProduct) ? S.brief : null;
    if (changed && (wasAuto || !typed.trim())) {
      S.dk.draft = '';
      S.dk.autoDraft = '';
    }
    if (brief && (!typed.trim() || typed === S.dk.autoDraft)) {
      S.dk.autoDraft = composeDkPrompt(brief, S.dk.preset || 'product-kit');
      S.dk.draft = S.dk.autoDraft;
    }
    renderDesignKit();
    return;
  }
  if (ev.target.id === 'dk-dk-files') { uploadDkFiles(ev.target.files, 'task'); return; }
  if (ev.target.id === 'dk-dk-reply-files') {
    S.dk.replyDraft = (qs('#dk-dk-reply-text') && qs('#dk-dk-reply-text').value) || S.dk.replyDraft;
    S.dk.replyUrlsText = (qs('#dk-dk-reply-urls') && qs('#dk-dk-reply-urls').value) || S.dk.replyUrlsText;
    uploadDkFiles(ev.target.files, 'reply');
    return;
  }
}

function handleDkSubmit(ev) {
  if (ev.target.id === 'dk-dk-reply-form') {
    ev.preventDefault();
    replyDkRoom();
  }
}

function handleHomeClick(ev) {
  if (handlePickSync(ev)) return;
  const all = ev.target.closest('[data-action="all"]');
  if (all) {
    S.homeCategory = '全部'; S.search = '';
    renderHome();
    document.getElementById('dk-grid').scrollIntoView({ behavior: 'smooth', block: 'start' });
    return;
  }
  const quick = ev.target.closest('[data-quick]');
  if (quick) { go(quick.dataset.quick); return; }
  const cat = ev.target.closest('[data-cat]');
  if (cat) { S.homeCategory = cat.dataset.cat; renderHome(); return; }
  if (ev.target.closest('#dk-prompt-send')) {
    const text = qs('#dk-prompt-input').value.trim();
    if (!text) return toast('先写一句要做什么', 'warn');
    sessionStorage.setItem('meitu_prompt', text);
    const route = /视频|口播|短视频|分镜/i.test(text) ? 'video'
      : /详情|A\+/i.test(text) ? 'detail-page'
        : /复刻|参考/i.test(text) ? 'clone'
          : /图文|社媒|种草/i.test(text) ? 'social-kit'
            : /抠图|白底|扩图|变清晰|DesignKit|设计室/i.test(text) ? 'designkit-new' : 'product-kit';
    if (route === 'designkit-new') {
      S.dk.preset = /抠图/.test(text) ? 'cutout' : /白底/.test(text) ? 'white-bg' : /扩图/.test(text) ? 'expand' : /变清晰|清晰/.test(text) ? 'clarity' : 'product-kit';
      S.dk.draft = text;
    }
    go(route);
  }
}

function handlePickSync(ev) {
  if (ev.target.closest('[data-picker-close]')) { closePicker(); return true; }
  const pick = ev.target.closest('[data-pick-product]');
  if (pick) {
    const raw = pick.dataset.pickProduct;
    const target = (raw && raw !== '1') ? raw : S.route;
    openPicker(target);
    return true;
  }
  const sync = ev.target.closest('[data-sync-product]');
  if (sync) {
    syncProduct(Number(sync.dataset.syncProduct), sync.dataset.syncTarget || S.route);
    return true;
  }
  return false;
}

function handleWorkClick(ev) {
  const route = S.route;
  if (handlePickSync(ev)) return;
  if (route === 'video') return handleVideoClick(ev);
  if (!TOOLS[route]) return;
  if (ev.target.closest('[data-goto-product]')) { location.href = '/pages/商品档案.html'; return; }
  if (ev.target.closest('#dk-toggle-mock')) { S.showMock = !S.showMock; renderWork(); return; }
  const thumb = ev.target.closest('[data-thumb]');
  if (thumb) {
    const key = thumb.dataset.thumb;
    const base = [...S.bases, ...S.refs].find((b) => b.base_key === key);
    if (!base) return;
    if (!base.selectable) { toast(base.used ? '这张底图已经用过，不能二次生成' : (base.blocked_reason || '底图不可选'), 'warn'); return; }
    if (S.selected.has(key)) S.selected.delete(key);
    else {
      if (S.selected.size >= 3) return toast('每批最多 3 张底图', 'warn');
      S.selected.add(key);
    }
    renderThumbs();
    updateGoState();
    return;
  }
  const tab = ev.target.closest('[data-tab]');
  if (tab) { S.tab = tab.dataset.tab; renderThumbs(); return; }
  const mod = ev.target.closest('[data-module]');
  if (mod) {
    const key = mod.dataset.module;
    if (S.modules.has(key)) S.modules.delete(key); else S.modules.add(key);
    mod.classList.toggle('on', S.modules.has(key));
    return;
  }
  if (ev.target.id === 'dk-go') { startKit(); return; }
  if (ev.target.id === 'dk-refresh') { loadContext({ keep: true }).then(() => { renderWork(); toast('已刷新', 'ok'); }).catch((e) => toast(e.message, 'bad')); return; }
  if (ev.target.closest('[data-bind]')) { bindThread(); return; }
  const qa = ev.target.closest('[data-qa]');
  if (qa) { S.qaAssetId = Number(qa.dataset.qa); renderWork(); return; }
  const parent = ev.target.closest('[data-parent]');
  if (parent) {
    const sel = qs('#dk-edit-parent');
    if (sel) sel.value = String(parent.dataset.parent);
    toast(`父图已设为 #${parent.dataset.parent}`, 'ok');
    return;
  }
  if (ev.target.id === 'dk-qa-submit') { submitQA(); return; }
  if (ev.target.id === 'dk-qa-close') { S.qaAssetId = null; renderWork(); return; }
  if (ev.target.id === 'dk-edit-submit') { submitEdit(); return; }
  if (ev.target.id === 'dk-set-create') { createSet(); return; }
  if (ev.target.id === 'dk-export') { exportSets(); return; }
  if (ev.target.id === 'dk-lightbox-close') return;
  const zoom = ev.target.closest('[data-zoom]');
  if (zoom) openLightbox(zoom.dataset.zoom);
}

function updateGoState() {
  const tool = TOOLS[S.tool];
  const btn = qs('#dk-go');
  const hint = qs('#dk-go-hint');
  if (!btn || !tool) return;
  const can = S.productId && S.selected.size >= 2 && !S.busy;
  btn.disabled = !can;
  if (hint) hint.textContent = can ? `已选 ${S.selected.size} 张底图 · 每个底图产出 1 张` : '先选商品，并勾选 2–3 张底图';
  const count = qs('#dk-base-count');
  if (count) count.textContent = `已选 ${S.selected.size} / 3`;
}

function handleWorkChange(ev) {
  if (S.route === 'video') {
    if (ev.target.id === 'vid-filter') { S.video.stage = ev.target.value; loadVideoList().then(renderVideo).catch((e) => toast(e.message, 'bad')); }
    if (ev.target.id === 'vid-product') {
      const next = Number(ev.target.value);
      if (next) {
        clearSyncedNote();
        clearVideoBrief();
        S.productId = next;
        loadContext({ keep: true }).then(() => { renderVideo(); toast('商品已切换；点「一键同步」再取新档案事实', 'ok'); }).catch((e) => toast(e.message, 'bad'));
      }
    }
    return;
  }
  if (ev.target.id === 'dk-product') {
    const next = Number(ev.target.value);
    if (!next) return;
    if (String(next) !== String(S.productId)) clearSyncedNote();
    S.productId = next; S.productSearch = ''; S.selected.clear(); S.selectedAssets.clear();
    loadContext().then(renderWork).catch((e) => toast(e.message, 'bad'));
    return;
  }
  if (ev.target.id === 'dk-platform') S.settings.platform = ev.target.value;
  if (ev.target.id === 'dk-language') S.settings.language = ev.target.value;
  if (ev.target.id === 'dk-ratio') S.settings.ratio = ev.target.value;
  if (ev.target.id === 'dk-style') S.settings.style = ev.target.value;
  if (ev.target.dataset.pick) {
    const id = Number(ev.target.dataset.pick);
    if (ev.target.checked) S.selectedAssets.add(id); else S.selectedAssets.delete(id);
  }
}

async function handleVideoClick(ev) {
  if (ev.target.id === 'vid-focus') { S.video.focus = !S.video.focus; renderVideo(); return; }
  const prod = ev.target.closest('[data-prod]');
  if (prod) {
    try { S.video.detail = await m6(`/production?id=${prod.dataset.prod}`); renderVideo(); }
    catch (err) { toast(err.message, 'bad'); }
    return;
  }
  if (ev.target.id === 'vid-create') {
    try {
      const created = await m6('/production_create', { method: 'POST', body: {
        product_id: Number(qs('#vid-product').value),
        brief: {
          duration_s: Number(qs('#vid-duration').value), ratio: qs('#vid-ratio').value,
          audience: qs('#vid-audience') ? qs('#vid-audience').value.trim() : '',
          scene: qs('#vid-scene') ? qs('#vid-scene').value.trim() : '',
          selling_point: qs('#vid-selling') ? qs('#vid-selling').value.trim() : '',
        },
      } });
      toast(`生产单 ${created.production_code || ''} 已建`, 'ok');
      await loadVideoList(created.id);
      renderVideo();
    } catch (err) { toast(err.message, 'bad'); }
    return;
  }
  const dir = ev.target.closest('[data-dir]');
  if (dir && S.video.detail) {
    try {
      await m6('/direction_select', { method: 'POST', body: { production_id: S.video.detail.id, direction_id: Number(dir.dataset.dir) } });
      toast('方向已选，进入提示词段', 'ok');
      await loadVideoList(S.video.detail.id); renderVideo();
    } catch (err) { toast(err.message, 'bad'); }
    return;
  }
  if (ev.target.id === 'run-qc' && S.video.detail) {
    try {
      const r = await m6('/prompt_check', { method: 'POST', body: { production_id: S.video.detail.id } });
      toast(`质检完成：must_fix=${r.must_fix}，${r.passed ? '通过' : '未通过'}`, r.passed ? 'ok' : 'warn');
      await loadVideoList(S.video.detail.id); renderVideo();
    } catch (err) { toast(err.message, 'bad'); }
    return;
  }
  if (ev.target.id === 'review-pass' && S.video.detail) {
    try {
      await m6('/video_review', { method: 'POST', body: { production_id: S.video.detail.id, verdict: 'pass', summary: qs('#review-summary').value || '通过' } });
      toast('诊断通过，进入发布段', 'ok');
      await loadVideoList(S.video.detail.id); renderVideo();
    } catch (err) { toast(err.message, 'bad'); }
    return;
  }
  if (ev.target.id === 'review-rework' && S.video.detail) {
    const issue = qs('#review-issue').value.trim();
    if (!issue) return toast('返工必须写一条问题', 'warn');
    try {
      await m6('/video_review', { method: 'POST', body: {
        production_id: S.video.detail.id, verdict: 'rework', summary: qs('#review-summary').value || '返工',
        issues: [{ category: qs('#review-category').value || 'other', issue, decision: 'rework', note: '页面人工录入' }],
      } });
      toast('已返工回 prompt', 'ok');
      await loadVideoList(S.video.detail.id); renderVideo();
    } catch (err) { toast(err.message, 'bad'); }
    return;
  }
  const zoom = ev.target.closest('[data-zoom]');
  if (zoom) openLightbox(zoom.dataset.zoom);
}

async function handleWorkSubmit(ev) {
  if (S.route !== 'video' || !S.video.detail) return;
  ev.preventDefault();
  const form = ev.target;
  const id = S.video.detail.id;
  try {
    if (form.id === 'prompt-form') {
      await m6('/prompt_create', { method: 'POST', body: {
        production_id: id, prompt_text: qs('#prompt-text').value.trim(),
        hook: qs('#prompt-hook').value.trim(), cta: qs('#prompt-cta').value,
        change_note: qs('#prompt-note').value.trim() || '页面新建',
      } });
      toast('新 prompt 版本已落库', 'ok');
    } else if (form.id === 'qc-form') {
      await m6('/qc_confirm', { method: 'POST', body: { production_id: id, confirmed_by: qs('#qc-by').value.trim() } });
      toast('QC 已确认，进入生成段', 'ok');
    } else if (form.id === 'generation-form') {
      await m6('/generation_submit', { method: 'POST', body: {
        production_id: id, budget_points: Number(qs('#gen-budget').value),
        channel: qs('#gen-channel').value.trim(), project_url: qs('#gen-project').value.trim(),
      } });
      toast('生成任务卡已提交，等待回传', 'ok');
    } else if (form.id === 'return-form') {
      const file = qs('#return-file').files[0];
      if (!file) return toast('先选 MP4/MOV 文件', 'warn');
      const fd = new FormData();
      fd.append('production_id', String(id));
      fd.append('file', file);
      fd.append('filename', file.name);
      fd.append('watermark_checked', qs('#return-checked').checked ? '1' : '0');
      fd.append('watermark_result', qs('#return-watermark').value);
      const r = await m6('/video_return', { method: 'POST', body: fd });
      toast(r.blocked ? `回传被拦：${r.blocked_reason}；停在回传` : '回传通过校验，进入诊断段', r.blocked ? 'bad' : 'ok');
    } else if (form.id === 'handoff-form') {
      const r = await m6('/production_publish_handoff', { method: 'POST', body: {
        production_id: id, account_handle: qs('#handoff-account').value.trim(),
        caption: qs('#handoff-caption').value.trim(), scheduled_at: qs('#handoff-schedule').value,
        scheduled_timezone: 'America/Los_Angeles',
      } });
      toast(`已建发布计划 ${r.plan && r.plan.plan_no ? r.plan.plan_no : ''}`, 'ok');
    } else {
      return;
    }
    await loadVideoList(id);
    renderVideo();
  } catch (err) { toast(err.message, 'bad'); }
}

function openLightbox(src) {
  const box = document.getElementById('dk-lightbox');
  document.getElementById('dk-lightbox-img').src = src;
  box.classList.add('open');
}

/* ---------------- 启动 ---------------- */
document.addEventListener('click', (ev) => {
  if (ev.target.closest('#dk-picker')) return;      // 选品弹层由自身监听
  if (ev.target.closest('#view-work')) return;      // 工作区内由 viewEl 统一处理，避免重复触发
  if (ev.target.closest('#view-designkit')) return; // 设计任务内由 viewDkEl 统一处理
  if (handlePickSync(ev)) return;
  const imagePreset = ev.target.closest('[data-image-preset]');
  if (imagePreset) {
    ev.preventDefault();
    S.dk.preset = imagePreset.dataset.imagePreset;
    if (S.productId) S.dk.dkProduct = Number(S.productId);
    const brief = S.brief && String(S.brief.product_id) === String(S.dk.dkProduct) ? S.brief : null;
    S.dk.autoDraft = brief ? composeDkPrompt(brief, S.dk.preset) : '';
    S.dk.draft = S.dk.autoDraft;
    go('designkit-new');
    return;
  }
  const presetLink = ev.target.closest('[data-dk-preset]');
  if (presetLink) {
    ev.preventDefault();
    S.dk.preset = presetLink.dataset.dkPreset;
    S.dk.draft = '';
    go('designkit-new');
    return;
  }
  const roomPreview = ev.target.closest('[data-dk-room-preview]');
  if (roomPreview) {
    ev.preventDefault();
    jumpDkRoom(roomPreview.dataset.dkRoomPreview);
    return;
  }
  if (ev.target.closest('#dk-cli-pill')) { go('designkit'); return; }
  const routeNode = ev.target.closest('[data-route]');
  if (routeNode) {
    const route = routeNode.dataset.route;
    const url = routeNode.dataset.url;
    const preset = routeNode.dataset.preset;
    if (preset) { S.dk.preset = preset; S.dk.draft = ''; }
    if (url) { window.open(url, '_blank', 'noopener'); return; }
    if (route) { go(route); return; }
    if (routeNode.dataset.stage === '待补') { toast('这个工具还没接进来，先记在待补清单里', 'warn'); return; }
  }
  if (S.route === 'home') handleHomeClick(ev);
  if (ev.target.id === 'dk-lightbox-close' || ev.target.id === 'dk-lightbox') {
    document.getElementById('dk-lightbox').classList.remove('open');
  }
  if (ev.target.id === 'dk-new') go('designkit-new');
  if (ev.target.id === 'dk-batch') go('product-kit');
});

viewEl.addEventListener('click', (ev) => {
  if (handlePickSync(ev)) return;
  if (S.route === 'video') handleVideoClick(ev);
  else if (TOOLS[S.route]) handleWorkClick(ev);
});
viewEl.addEventListener('change', handleWorkChange);
viewEl.addEventListener('submit', handleWorkSubmit);
viewEl.addEventListener('input', (ev) => {
  if (ev.target.id === 'dk-product-q') {
    S.productSearch = ev.target.value.trim();
    const sel = qs('#dk-product');
    if (sel) {
      sel.innerHTML = productOptions(S.productSearch);
      sel.value = S.productId == null ? '' : String(S.productId);
    }
    return;
  }
  if (ev.target.id === 'vid-audience' || ev.target.id === 'vid-scene' || ev.target.id === 'vid-selling') {
    S.video.brief = {
      ...(S.video.brief || {}),
      [ev.target.id === 'vid-audience' ? 'audience' : ev.target.id === 'vid-scene' ? 'scene' : 'selling_point']: ev.target.value,
    };
    return;
  }
  if (ev.target.id === 'dk-note') S.note = ev.target.value;
});

viewDkEl.addEventListener('click', handleDkClick);
viewDkEl.addEventListener('input', handleDkInput);
viewDkEl.addEventListener('change', handleDkChange);
viewDkEl.addEventListener('submit', handleDkSubmit);

/* 选品弹层：点击遮罩/关闭、选中商品、搜索都在这里收口 */
const pickerEl = document.getElementById('dk-picker');
if (pickerEl) {
  pickerEl.addEventListener('click', (ev) => {
    if (ev.target.id === 'dk-picker' || ev.target.closest('[data-picker-close]')) { closePicker(); return; }
    const card = ev.target.closest('[data-pick-id]');
    if (card) {
      const id = Number(card.dataset.pickId);
      const target = S.picker.target || S.route;
      closePicker();
      syncProduct(id, target);
    }
  });
  pickerEl.addEventListener('input', (ev) => {
    if (ev.target.id !== 'dk-picker-q') return;
    S.picker.q = ev.target.value;
    const body = qs('#dk-picker .dk-picker-body');
    if (body) body.innerHTML = pickerBodyHTML();
    const count = qs('#picker-count');
    if (count) count.textContent = `${pickerFiltered().length} / ${S.picker.items.length} 个商品 · 只列未归档`;
  });
}
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && S.picker.open) closePicker();
});

async function boot() {
  try {
    const resp = await fetch('/health', { cache: 'no-store' });
    const health = await resp.json();
    S.mock = !!(health.llm && health.llm.mock);
  } catch { S.mock = true; }
  const deepPid = Number(new URLSearchParams(location.search).get('product_id') || 0);
  if (deepPid) {
    S.productId = deepPid;
    try { await loadContext(); } catch { /* 商品不存在时下面照旧展示空态 */ }
  }
  window.addEventListener('hashchange', applyRoute);
  applyRoute();
  loadDkStatus()
    .then((s) => (s && s.connected ? loadDkRooms().then(renderHomeRecent) : null))
    .catch(() => { updateDkPill(); });
}

boot();
