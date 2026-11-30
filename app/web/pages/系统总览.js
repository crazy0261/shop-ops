import '/nav.js';
import { api, toast, fmtTime, escapeHtml, getHealth } from '/app.js';

const $ = (id) => document.getElementById(id);

const TYPE_LABEL = {
  'insight.report.generated': '经营日报生成',
  'listing.drafted': 'Listing 建草稿',
  'listing.precheck_passed': 'Listing 预检通过',
  'listing.submitted': 'Listing 提交',
  'ops.review_start': '开始人工审核',
  'ops.review_decide': '人工判定',
  'ops.night_queue': '生成夜间队列',
  'ops.collect_group_save': '保存关键词组',
  'm5.analyze.done': '视频拉片完成',
  'm6.production': '视频生产单',
};

/* ---------------- 能力矩阵配置（数字取本机库，取不到写「待补」） ---------------- */

const ICON = {
  sourcing: '<path d="M4 8l8-4 8 4-8 4-8-4Z"/><path d="M4 8v9l8 4 8-4V8M12 12v9"/>',
  products: '<path d="M4 5h16v14H4z"/><path d="M8 9h8M8 13h8M8 17h5"/>',
  queue: '<path d="M4 6h16M4 12h16M4 18h10"/><circle cx="19" cy="18" r="2.4"/>',
  collect: '<path d="M6 4h12v16H6z"/><path d="m9 9 5-2v6a2.5 2.5 0 1 1-2-2.4"/>',
  library: '<path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"/>',
  studio: '<path d="M4 5h16v14H4z"/><path d="m5 17 4-4 3 3 2-2 5 5"/><path d="M8 9h.01"/>',
  publish: '<path d="M4 5h16v14H4z"/><path d="m9 9 6 3-6 3V9Z"/><path d="M8 20v1M16 20v1"/>',
  tasks: '<path d="M5 4h14v16H5z"/><path d="m8 10 2 2 4-4M8 16h8"/>',
  insight: '<path d="M4 19V5M4 19h16"/><path d="M8 15v-4M12 15V8M16 15v-6"/>',
};

const CAPS = [
  {
    label: '1688 选品台',
    href: '/pages/货源接入.html',
    icon: ICON.sourcing,
    desc: '在 1688 找货，价格、起订量、商详一路可查。',
    bullets: [
      '搜货：输关键词，直接出商品和报价',
      '选货：勾中即入候选池，随时回看',
      '筛货：按价格、类目、状态缩小范围',
    ],
    stat: { key: 'sourcing_offers', unit: '条货盘' },
    feature: true,
  },
  {
    label: '商品档案',
    href: '/pages/商品档案.html',
    icon: ICON.products,
    desc: '商品、SKU、平台信息，一处建成主档。',
    bullets: [
      '建主档：标题、成本、重量、尺寸一处维护',
      '管 SKU：每个 SKU 的库存和价格独立改',
      '看平台：TikTok 店铺商品只读对照',
    ],
    stat: { key: 'products', unit: '件已建档' },
  },
  {
    label: '产品发布队列',
    href: '/pages/产品发布队列.html',
    icon: ICON.queue,
    desc: '选中 Listing，按节奏逐条上架。',
    bullets: [
      '排队：加入队列，进度一眼看到',
      '传送：10–60 秒一条，按顺序上架',
      '兜底：失败自动退回，可人工重试',
    ],
    stat: { key: 'listings', unit: '条 Listing' },
  },
  {
    label: 'TikTok 采集台',
    href: '/pages/TikTok采集台.html',
    icon: ICON.collect,
    desc: '按关键词抓公开视频，表现数据一次入库。',
    bullets: [
      '采视频：多组关键词跑，重复自动去掉',
      '看表现：播放、点赞、作者一屏排',
      '存封面：9:16 封面本地入库',
    ],
    stat: { key: 'video_items', unit: '条采集' },
  },
  {
    label: '素材双库',
    href: '/pages/TikTok采集台.html#library',
    icon: ICON.library,
    desc: '采回的封面和原图分库归档，随时翻、随时比。',
    bullets: [
      '看封面：9:16 封面墙，点开即看大图',
      '比原图：ins 样本同图并排',
      '快筛：批次、热度、尺寸一筛即得',
    ],
    stat: { key: 'media_assets', unit: '件媒体资产' },
  },
  {
    label: '美图工作室',
    href: '/pages/美图工作室.html',
    icon: ICON.studio,
    desc: '一套原图，出整组商品图和带货视频。',
    bullets: [
      '出图：商品套图、A+ 详情、爆款复刻',
      '出片：八段视频流程，产物回传',
      '交付：图组和成片可预览、导出',
    ],
    stat: { key: 'productions', unit: '条生产单' },
  },
  {
    label: '发布工作台',
    href: '/pages/发布工作台.html',
    icon: ICON.publish,
    desc: '图文、视频一次排好，从检查到回执全走完。',
    bullets: [
      '排期：TikTok / IG 双平台日历一起排',
      '预检：12 项检查，缺项先拦下',
      '回执：每条发布留证，成功失败都能查',
    ],
    stat: { key: 'publish_plans', unit: '条发布计划' },
  },
  {
    label: '任务与模型',
    href: '/pages/任务中心.html',
    icon: ICON.tasks,
    desc: '后台任务和 32 类模型，一个入口跑完。',
    bullets: [
      '跑任务：选类型、填参数，即刻入队',
      '看状态：排队、运行、完成全程可追',
      '调模型：文本、图像、音频、视频同一入口',
    ],
    stat: { key: 'tasks', unit: '条任务' },
  },
  {
    label: '经营复盘',
    href: '/pages/经营日报.html',
    icon: ICON.insight,
    desc: '资金、日报、28 天指标，一本账算清。',
    bullets: [
      '看日报：T-1 指标逐日回看',
      '对资金：流水、汇率、利润表一处核',
      '追原始：每个结论都能回到原始指标',
    ],
    stat: { key: 'metrics_daily', unit: '天指标' },
  },
];

/* ---------------- 工具 ---------------- */

function chip(text, kind = '') {
  return `<span class="v3-chip ${kind}"><span class="dot"></span>${escapeHtml(text)}</span>`;
}

function meter(score) {
  const kind = score >= 90 ? '' : score >= 60 ? 'warn' : 'bad';
  return `<div class="v3-meter ${kind}"><div class="bar"><i style="width:${Math.max(0, Math.min(100, score))}%"></i></div><span class="num">${score}</span></div>`;
}

function relTime(iso) {
  if (!iso) return { main: '—', sub: '' };
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return { main: String(iso), sub: '' };
  const now = Date.now();
  const diff = Math.max(0, now - d.getTime()) / 1000;
  if (diff < 60) return { main: '刚刚', sub: '' };
  if (diff < 3600) return { main: `${Math.floor(diff / 60)} 分钟前`, sub: '' };
  if (diff < 86400) return { main: `${Math.floor(diff / 3600)} 小时前`, sub: '' };
  const pad = (n) => String(n).padStart(2, '0');
  return { main: `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, sub: `${pad(d.getHours())}:${pad(d.getMinutes())}` };
}

function fmtDayParts(iso) {
  if (!iso) return { day: '—', time: '' };
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return { day: String(iso), time: '' };
  const pad = (n) => String(n).padStart(2, '0');
  return { day: `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, time: `${pad(d.getHours())}:${pad(d.getMinutes())}` };
}

/* ---------------- 时钟（每秒走） ---------------- */

const ZONES = [
  ['America/Los_Angeles', '洛杉矶 · PT'],
  ['America/New_York', '纽约 · ET'],
  ['Asia/Shanghai', '北京 · CST'],
];

function tickClocks() {
  const now = new Date();
  $('clocks').innerHTML = ZONES.map(([tz, label]) => {
    const time = new Intl.DateTimeFormat('zh-CN', {
      timeZone: tz, hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
    }).format(now);
    const day = new Intl.DateTimeFormat('zh-CN', {
      timeZone: tz, month: '2-digit', day: '2-digit', weekday: 'short',
    }).format(now);
    return `<div class="v3-clock"><div class="z">${label}</div><div class="h">${time}</div><div class="d">${day}</div></div>`;
  }).join('');
}

/* ---------------- Hero ---------------- */

function renderHero(health, data) {
  const rows = health?.db?.rows || {};
  const tables = health?.db?.tables;
  const size = health?.db?.size_mb;
  const version = health?.version || '';
  if (version) $('heroVersion').textContent = `V${version}`;

  const stats = [
    ['商品档案', rows.products, '件', '本机在建'],
    ['素材资产', rows.media_assets, '件', '封面 / 图组 / 视频'],
    ['发布计划', rows.publish_plans, '条', '含沙箱回执'],
    ['数据表', tables, '张', size ? `${size} MB · SQLite WAL` : 'SQLite WAL'],
  ];
  $('heroStats').innerHTML = stats.map(([k, v, unit, s]) => `
    <div class="ov-stat">
      <div class="k">${k}</div>
      <div class="v">${v == null ? '待补' : Number(v).toLocaleString('zh-CN')}<small>${v == null ? '' : unit}</small></div>
      <div class="s">${escapeHtml(s)}</div>
    </div>`).join('');

  const stampTime = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date());
  $('ledgerStamp').textContent = `SYNC ${stampTime}`;

  const foot = $('heroFoot');
  foot.innerHTML = `<span>SQLite · WAL${size ? ` · ${size} MB` : ''}</span><span>127.0.0.1:8790</span>`;

  const llm = health?.llm || data?.system?.llm || {};
  const worker = health?.worker || {};
  const flags = [
    `<span class="ov-flag"><span class="dot"></span><b>本机运行</b> 仅本机</span>`,
    `<span class="ov-flag"><span class="dot ${llm.mock ? 'warn' : ''}"></span>AI 通道 <b>${llm.mock ? '演示模式' : '真实通道'}</b></span>`,
    `<span class="ov-flag"><span class="dot ${worker.thread_alive ? '' : 'warn'}"></span>Worker <b>${worker.thread_alive ? '运行中' : '未运行'}</b>${worker.counts ? ` · ${worker.counts.done || 0} done` : ''}</span>`,
    `<button class="ov-flag" id="btn-refresh" type="button" style="cursor:pointer">刷新数据</button>`,
  ];
  $('heroFlags').innerHTML = flags.join('');
  $('btn-refresh')?.addEventListener('click', () => {
    boot();
    toast('已按本机库重新拉取', 'ok');
  });

  if (version) $('footVersion').textContent = `GENERAL COMMERCE WORKBENCH · V${version}`;
}

/* ---------------- 提示条 ---------------- */

function renderHints(data) {
  const hints = data.overlap_hints || [];
  if (!hints.length) { $('hints').innerHTML = ''; return; }
  $('hints').innerHTML = hints.map((h) => `
    <div class="v3-note ${h.level === 'warn' ? 'warn' : ''}">
      <span class="ico">NOTE</span>
      <span>${escapeHtml(h.text)} · <a href="${h.href}">去处理</a></span>
    </div>`).join('');
}

/* ---------------- 能力矩阵 ---------------- */

function renderCaps(health) {
  const rows = health?.db?.rows || {};
  $('caps').innerHTML = CAPS.map((c, i) => {
    const count = rows[c.stat.key];
    const stat = count == null
      ? '<span class="ov-cap-stat">待补</span>'
      : `<span class="ov-cap-stat"><b>${Number(count).toLocaleString('zh-CN')}</b>${escapeHtml(c.stat.unit)}</span>`;
    return `<a class="ov-cap${c.feature ? ' feature' : ''}" href="${c.href}">
      <div class="ov-cap-top">
        <span class="ov-cap-ico"><svg viewBox="0 0 24 24" aria-hidden="true">${c.icon}</svg></span>
        <span class="ov-cap-idx">${String(i + 1).padStart(2, '0')} / 09</span>
      </div>
      <h3>${escapeHtml(c.label)}</h3>
      <p class="desc">${escapeHtml(c.desc)}</p>
      <ul class="ov-cap-list">${c.bullets.map((b) => `<li>${escapeHtml(b)}</li>`).join('')}</ul>
      <div class="ov-cap-foot">${stat}<span class="ov-cap-go">进入 →</span></div>
    </a>`;
  }).join('');
}

/* ---------------- 今日运营 ---------------- */

function renderRhythm(rhythm) {
  const tiers = rhythm.tiers || [];
  const sum = tiers.reduce((acc, t) => {
    acc.published += t.published || 0;
    acc.planned += t.planned || 0;
    acc.target += t.target || 0;
    return acc;
  }, { published: 0, planned: 0, target: 0 });

  $('rhythmSum').innerHTML = `
    <div class="big">${sum.published}<small>已发布 / 目标 ${sum.target}</small></div>
    <div class="txt">已排期 ${sum.planned} 条${rhythm.outside_window ? ` · 窗口外还有 ${rhythm.outside_window} 条` : ''}</div>
    <div class="right">
      ${chip(`洛杉矶 ${rhythm.today || '—'}`, 'info')}
      ${sum.published >= sum.target && sum.target > 0 ? chip('今日达成', 'ok') : chip('还差 ' + Math.max(0, sum.target - sum.published) + ' 条', 'warn')}
    </div>`;

  $('rhythm').innerHTML = tiers.map((t) => {
    const cls = t.state === 'done' ? 'shot' : t.state === 'in_window' ? 'due' : 'pending';
    const state = t.state === 'done' ? chip('已达成', 'ok') : t.state === 'in_window' ? chip('窗口内', 'warn') : chip('待排', 'info');
    const pct = t.target ? Math.min(100, Math.round(((t.published || 0) / t.target) * 100)) : 0;
    return `<div class="v3-tier ov-tier ${cls}">
      <div class="top"><span class="name">${escapeHtml(t.label)}</span><span class="win">${escapeHtml(t.window)}</span></div>
      <div class="counts">
        <div><b>${t.published}</b><span>已发布</span></div>
        <div><b>${t.planned}</b><span>已排期</span></div>
        <div><b>${t.target}</b><span>目标</span></div>
      </div>
      <div class="state">${state}</div>
      <div class="ov-tier-bar"><i style="width:${pct}%"></i></div>
    </div>`;
  }).join('') || `<div class="v3-empty small">没有档位数据</div>`;

  $('rhythm-note').innerHTML = `<span class="ico">i</span><span>${escapeHtml(rhythm.note || '按洛杉矶时区计算；无排期就是 0。')}</span>`;
}

function renderTodayNext(data) {
  const el = $('todayNext');
  if (!el) return;
  const rhythm = data.publish_rhythm || {};
  const tiers = rhythm.tiers || [];
  const target = tiers.reduce((s, t) => s + (t.target || 0), 0);
  const published = tiers.reduce((s, t) => s + (t.published || 0), 0);
  const gap = Math.max(0, target - published);
  const pending = Number((data.cards || {}).review_pending?.count || 0);
  const scheduled = (data.schedule || []).length;
  const rows = [];

  const num = (i) => String(i + 1).padStart(2, '0');
  if (gap > 0) rows.push([`补 ${gap} 条到今日档位`, '发布工作台', '/pages/发布工作台.html']);
  else if (target > 0) rows.push(['今日三档已达成', '发布工作台', '/pages/发布工作台.html']);
  if (pending > 0) rows.push([`复核 ${pending} 件待判商品`, '商品档案', '/pages/商品档案.html']);
  if (scheduled > 0) rows.push([`确认 ${scheduled} 条待发排期`, '产品发布队列', '/pages/产品发布队列.html']);
  if (!rows.length) rows.push(['今日没有待办', '总览', '#']);

  el.hidden = false;
  el.innerHTML = `<div class="ov-next-head">下一步 / NEXT</div>` + rows.map(([t, m, href], i) => `
    <a class="ov-next-row" href="${href}">
      <span class="n">${num(i)}</span>
      <span class="t">${escapeHtml(t)}</span>
      <span class="m">${escapeHtml(m)}</span>
      <span class="a">→</span>
    </a>`).join('');
}

function renderLastPublish(row) {
  if (!row) {
    $('last-publish').innerHTML = `<div class="v3-empty small"><strong>还没有发布回执</strong>先建计划，有回执才写已发布。<div><a class="v3-btn small ghost" href="/pages/发布工作台.html">去发布台</a></div></div>`;
    return;
  }
  const sandbox = row.is_sandbox || String(row.platform_ref || '').startsWith('SBX');
  $('last-publish').innerHTML = `
    <div class="v3-kv">
      <div class="k">计划</div><div class="v">${escapeHtml(row.plan_no || '—')} ${sandbox ? chip('沙箱回执', 'warn') : chip('平台回执', 'ok')}</div>
      <div class="k">账号</div><div class="v">${escapeHtml(row.account_handle || '—')} · ${escapeHtml(row.platform || '—')}</div>
      <div class="k">商品</div><div class="v">${escapeHtml(row.product_name || '—')}</div>
      <div class="k">类型</div><div class="v">${row.content_type === 'video' ? '视频' : '照片轮播'}</div>
      <div class="k">时间</div><div class="v">${escapeHtml(fmtTime(row.published_at || row.scheduled_at))}</div>
      <div class="k">证据</div><div class="v">${row.evidence_keys && row.evidence_keys.length ? escapeHtml(row.evidence_keys.slice(0, 4).join(' / ')) + (row.evidence_keys.length > 4 ? ` +${row.evidence_keys.length - 4}` : '') : '<span class="empty">待补：没有证据键</span>'}</div>
    </div>`;
}

function renderAutopilot(auto) {
  const on = !!auto.enabled;
  const slots = (auto.slots || []).map((s) => `<span class="v3-chip">${escapeHtml(s)} PT</span>`).join(' ');
  const accounts = (auto.accounts || []).map((a) => `<span class="v3-chip info">${escapeHtml(a.handle || a.label)}</span>`).join(' ');
  $('autopilot').innerHTML = `
    <div class="v3-toolbar" style="margin-bottom:12px">
      ${on ? chip('运行中', 'ok') : chip('未启用', 'warn')}
      <span class="spacer"></span>
      <button class="v3-btn small ${on ? 'ghost' : 'amber'}" id="btn-autopilot" type="button">${on ? '暂停' : '开启'}</button>
    </div>
    <div class="v3-kv">
      <div class="k">节奏</div><div class="v">${(auto.accounts || []).length} 个启用账号 × ${auto.per_day || 3} 条/天</div>
      <div class="k">时段</div><div class="v">${slots || '—'}</div>
      <div class="k">图数</div><div class="v">${auto.image_min || 2}–${auto.image_max || 5} 张/组</div>
      <div class="k">账号</div><div class="v">${accounts || '<span class="empty">待补：未绑定 TikTok 账号</span>'}</div>
    </div>
    <p class="v3-sub" style="margin:12px 0 0;line-height:1.6">${escapeHtml(auto.note || '')}</p>`;
  $('btn-autopilot').addEventListener('click', async () => {
    try {
      await api('/api/v1/ops/autopilot_save', { method: 'POST', body: { enabled: !on } });
      toast(on ? '已暂停自动发布' : '已开启自动发布（只影响本机计划，不代连平台）');
      setTimeout(() => boot(), 400);
    } catch (err) {
      toast(err.message || '操作失败', 'bad');
    }
  });
}

/* ---------------- 生产线 ---------------- */

function renderPipeline(steps) {
  $('pipeline').innerHTML = steps.map((s, i) => {
    const inner = `
      <span class="n">STEP 0${i + 1}</span>
      <span class="t">${escapeHtml(s.label)}</span>
      <span class="c">${s.count}</span>
      <span class="s">${escapeHtml(s.sub || '')}${s.href ? '' : ' · 只读'}</span>
      <span class="go">${s.href ? '进入 →' : '只读'}</span>`;
    if (s.href) {
      return `<a class="ov-step${s.blocked ? ' is-blocked' : ''}" href="${s.href}">${inner}</a>`;
    }
    return `<div class="ov-step is-static${s.blocked ? ' is-blocked' : ''}">${inner}</div>`;
  }).join('');
}

/* ---------------- 待办 ---------------- */

function renderCards(cards) {
  const defs = [
    ['review_pending', '待人工判断'],
    ['ready_to_publish', '成品待上架'],
    ['running_tasks', '运行中任务'],
  ];
  $('cards').innerHTML = defs.map(([key, fallback]) => {
    const c = cards[key] || {};
    const cls = key === 'review_pending' ? ' is-warn' : key === 'ready_to_publish' ? ' is-ok' : '';
    const inner = `
      <div class="k">${escapeHtml(c.label || fallback)}</div>
      <div class="v">${c.count ?? 0}</div>
      <div class="s">${escapeHtml(c.hint || '')}</div>
      <span class="arrow">→</span>`;
    return c.href
      ? `<a class="ov-kpi${cls}" href="${c.href}">${inner}</a>`
      : `<div class="ov-kpi${cls}">${inner}</div>`;
  }).join('');
}

/* ---------------- 动态 / 待判定 ---------------- */

function renderActivity(rows) {
  if (!rows.length) { $('activity').innerHTML = `<div class="v3-empty small">还没有事件</div>`; return; }
  // 同类事件合并计数，只留最近一条的时间，避免刷屏
  const groups = [];
  for (const r of rows.slice(0, 60)) {
    let g = groups.find((x) => x.type === r.type);
    if (!g) { g = { type: r.type, count: 0, at: r.at, ref: r.ref_type, refId: r.ref_id, actors: [] }; groups.push(g); }
    g.count += 1;
    const actor = r.actor || 'system';
    if (!g.actors.includes(actor)) g.actors.push(actor);
  }
  $('activity').innerHTML = `<div class="ov-tl">${groups.slice(0, 6).map((g) => {
    const t = relTime(g.at);
    return `<div class="ov-tl-item">
      <span class="ov-tl-dot"></span>
      <div class="ov-tl-body">
        <span class="t">${escapeHtml(TYPE_LABEL[g.type] || g.type)}${g.count > 1 ? `<em class="ov-tl-n">×${g.count}</em>` : ''}</span>
        <span class="s">${escapeHtml(g.ref || '—')}${g.refId ? ` #${escapeHtml(g.refId)}` : ''} · ${escapeHtml(g.actors.slice(0, 2).join(' / '))}</span>
      </div>
      <div class="ov-tl-time">${escapeHtml(t.main)}${t.sub ? `<b>${escapeHtml(t.sub)}</b>` : ''}</div>
    </div>`;
  }).join('')}</div>`;
}

function renderReviewQueue(rows) {
  if (!rows.length) {
    $('review-queue').innerHTML = `<div class="v3-empty small"><strong>没有待判定案例</strong>去采集台准备一条视频。</div>`;
    return;
  }
  $('review-queue').innerHTML = `<div class="ov-review">${rows.slice(0, 6).map((r) => `
    <div class="ov-review-item">
      <div class="ov-review-thumb"><img src="/api/v1/m6/video_cover?id=${r.video_item_id}" alt="" loading="lazy" onerror="this.parentNode.classList.add('is-empty');this.remove()"></div>
      <div class="ov-review-body">
        <span class="t">${escapeHtml((r.title || r.hook || '未命名案例').slice(0, 70))}</span>
        <span class="s">@${escapeHtml(r.author_handle || '—')} · ${escapeHtml(String(r.likes ?? '—'))} 赞 · ${escapeHtml(r.duration_s ? r.duration_s + 's' : '时长待补')}</span>
      </div>
      ${chip(r.status_label || '待判定', 'warn')}
    </div>`).join('')}</div>`;
}

/* ---------------- 案例与排期 ---------------- */

function renderApproved(rows) {
  if (!rows.length) {
    $('approved').innerHTML = `
      <div class="v3-empty small" style="margin:18px 18px 12px"><strong>还没有人工确认的案例</strong>规则推断只是候选，人工确认才入库。<div><a class="v3-btn small ghost" href="/pages/TikTok采集台.html">去待判定</a></div></div>
      <div class="ov-rules">
        <div class="k">判定口径 / RULES</div>
        <div class="row"><b>01</b><span>可回放，证据能定位原帖</span></div>
        <div class="row"><b>02</b><span>素材不齐直接退回</span></div>
        <div class="row"><b>03</b><span>模型只建议，人工确认才生效</span></div>
      </div>`;
    return;
  }
  $('approved').innerHTML = `<div class="v3-table-wrap"><table class="v3-table">
    <thead><tr><th>案例</th><th>作者</th><th class="num">赞</th><th>判定</th><th>更新时间</th></tr></thead>
    <tbody>${rows.map((r) => `<tr>
      <td>${escapeHtml((r.title || r.hook || '—').slice(0, 64))}</td>
      <td class="muted">@${escapeHtml(r.author_handle || '—')}</td>
      <td class="num">${escapeHtml(String(r.likes ?? '—'))}</td>
      <td>${chip('人工确认', 'ok')}</td>
      <td class="muted">${escapeHtml(fmtTime(r.updated_at))}</td>
    </tr>`).join('')}</tbody></table></div>`;
}

function renderSchedule(rows) {
  if (!rows.length) {
    $('schedule').innerHTML = `<div class="v3-empty small"><strong>没有待发排期</strong>先建计划，再进日历。</div>`;
    return;
  }
  $('schedule').innerHTML = `<div class="ov-sched">${rows.map((r) => {
    const parts = fmtDayParts(r.scheduled_at || r.at_label);
    const statusKind = r.status === 'published' ? 'ok' : r.status === 'ready' ? 'warn' : 'info';
    return `<div class="ov-sched-item">
      <div class="ov-sched-date"><b>${escapeHtml(parts.day)}</b>${escapeHtml(parts.time)} PT</div>
      <div class="ov-sched-body">
        <div class="t">${escapeHtml(r.plan_no || '—')} · ${escapeHtml(r.product_name || r.content_type || '—')}</div>
        <div class="s">${escapeHtml(r.platform || '—')} / ${escapeHtml(r.account_handle || '—')} · ${escapeHtml(r.scheduled_timezone || 'America/Los_Angeles')}</div>
      </div>
      ${chip(r.status || 'draft', statusKind)}
    </div>`;
  }).join('')}</div>`;
}

/* ---------------- 系统底座 ---------------- */

function renderSystem(sys, health) {
  const db = sys.database || {};
  const llm = sys.llm || {};
  const env = sys.env || {};
  const worker = health?.worker || {};
  const taskTypes = health?.llm?.task_types;
  const rows = health?.db?.rows || {};

  const cells = [
    ['数据表', db.tables ?? '待补', '张', `${db.size_mb ?? 0} MB · SQLite WAL`],
    ['任务类型', taskTypes ?? '待补', '类', `${worker.handlers ?? '—'} 个 handler · 单进程 worker`],
    ['账号 / 店铺', `${env.accounts ?? 0} / ${env.stores ?? 0}`, '', `工作区 ${env.workspace || '—'}`],
    ['AI 通道', llm.mock ? '演示' : '真实', '', llm.key_present ? 'Key 已配置' : '待补：无模型 Key'],
  ];

  const pairs = [
    ['知识库路径', escapeHtml(sys.knowledge_path || '—'), true],
    ['模型网关', `<span class="badge">${llm.mock ? 'MOCK' : 'LIVE'}</span>32 类任务同一入口，无 Key 不伪造`],
    ['Worker', `<span class="badge">${worker.thread_alive ? 'RUNNING' : 'STOPPED'}</span>每 ${worker.interval_s ?? '—'} 秒轮询 · 已处理 ${worker.processed ?? 0} · 失败 ${worker.counts?.failed ?? 0} · 重启标 interrupted`],
    ['边界', `<span class="badge">LOCAL ONLY</span><span class="badge">READ-ONLY 1688</span><span class="badge">SANDBOX PUBLISH</span>不下单 / 不改价 / 不退款；只打 SBX 回执`],
    ['临时视频', `${escapeHtml(sys.tmp_video_note || '')}（TTL ${sys.tmp_video_ttl_hours || 24}h）`],
    ['媒体与内容', `媒体 ${rows.media_assets ?? '待补'} · 内容 ${rows.content_items ?? '待补'} · 采集 ${rows.video_items ?? '待补'} · 事件 ${rows.events ?? '待补'}`],
  ];

  $('system').innerHTML = `
    <div class="ov-base-grid">
      ${cells.map(([k, v, unit, s]) => `
        <div class="ov-base-cell">
          <div class="k">${k}</div>
          <div class="v">${v}${unit ? `<small>${unit}</small>` : ''}</div>
          <div class="s">${escapeHtml(s)}</div>
        </div>`).join('')}
    </div>
    <div class="ov-base-rows">
      ${pairs.map(([k, v, mono]) => `
        <div class="ov-base-row">
          <div class="k">${k}</div>
          <div class="v${mono ? ' mono' : ''}">${v}</div>
        </div>`).join('')}
    </div>`;
}

/* ---------------- 启动 ---------------- */

async function boot() {
  tickClocks();
  try {
    const [overviewResult, healthResult] = await Promise.allSettled([
      api('/api/v1/ops/overview'),
      getHealth(),
    ]);
    if (overviewResult.status !== 'fulfilled') throw overviewResult.reason;
    const data = overviewResult.value.data || {};
    const health = healthResult.status === 'fulfilled' ? healthResult.value : null;

    renderHero(health, data);
    renderHints(data);
    renderCaps(health);
    renderRhythm(data.publish_rhythm || {});
    renderTodayNext(data);
    renderLastPublish(data.last_publish);
    renderAutopilot(data.autopilot || {});
    renderPipeline(data.pipeline || []);
    renderCards(data.cards || {});
    renderActivity(data.activity || []);
    renderReviewQueue(data.review_queue || []);
    renderApproved(data.approved_cases || []);
    renderSchedule(data.schedule || []);
    renderSystem(data.system || {}, health);
  } catch (err) {
    toast(err.message || '总览加载失败', 'bad');
    document.querySelector('main').insertAdjacentHTML('beforeend',
      `<div class="v3-note bad">加载失败：${escapeHtml(err.message || '未知错误')}。看服务端日志或 /health。</div>`);
  }
}

setInterval(tickClocks, 1000);
boot();
