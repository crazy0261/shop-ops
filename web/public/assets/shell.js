/* 通用电商工作台 · v0.2 原型外壳脚本
   职责：注入左栏与顶栏、店铺选择器、左栏收展记忆、toast / 弹窗 / 抽屉。
   页面只需：<body data-page="publish"> ... <main class="page"> ... </main> */

(function () {
  'use strict';

  // ---------- 左栏：7 组 18 项（PRD 2.4.3） ----------
  var NAV = [
    { group: '今天', items: [
      { id: 'index', label: '运营总览', href: 'index.html', ic: '◆' }
    ]},
    { group: '选品与档案', items: [
      { id: 'products', label: '商品档案', href: 'products.html', ic: '▤' },
      { id: 'shop', label: 'TikTok商城', href: 'https://shop.tiktok.com', ic: '↗', ext: true },
      { id: 'collect-1688', label: '1688 选品台', href: 'collect-1688.html', ic: '⌕' },
      { id: 'pricing', label: '选品定价', href: 'pricing.html', ic: '◈' },
      { id: 'queue', label: '产品发布队列', href: 'queue.html', ic: '≡' },
      { id: 'listing', label: '上架编辑', href: 'listing.html', ic: '✎' }
    ]},
    { group: '素材与学习', items: [
      { id: 'collect-ins', label: 'ins 采集 · 素材', href: 'collect-ins.html', ic: '◧' },
      { id: 'collect-tiktok', label: 'TikTok 采集 · 素材', href: 'collect-tiktok.html', ic: '▷' }
    ]},
    { group: '内容生产', items: [
      { id: 'studio', label: '美图工作室', href: 'studio.html', ic: '✦' }
    ]},
    { group: '发布与复盘', items: [
      { id: 'publish', label: '发布工作台', href: 'publish.html', ic: '⇪' },
      { id: 'tasks', label: '任务中心', href: 'tasks.html', ic: '◷' },
      { id: 'finance', label: '资金台账', href: 'finance.html', ic: '¥' },
      { id: 'report', label: '经营日报', href: 'report.html', ic: '▦' }
    ]},
    { group: '配置管理', items: [
      { id: 'stores', label: '店铺配置', href: 'stores.html', ic: '⊞' },
      { id: 'plugins', label: '插件配置', href: 'plugins.html', ic: '⊘' }
    ]},
    { group: '系统', items: [
      { id: 'system', label: '系统诊断', href: 'system.html', ic: '⚙' },
      { id: 'models', label: '模型台', href: 'models.html', ic: '◎' }
    ]}
  ];

  // ---------- 店铺（演示数据；真实系统从库里读） ----------
  var STORES = [
    { id: 'S1', alias: 'US-主力店', name: 'Aurora Home US Official', country: '美国', code: 'US', on: true },
    { id: 'S2', alias: 'US-测试店', name: 'Aurora Test Store', country: '美国', code: 'US', on: true, test: true },
    { id: 'S3', alias: 'UK-新店', name: 'Aurora Home UK', country: '英国', code: 'UK', on: false }
  ];

  var LS_STORE = 'shopops.store';
  var LS_NAV = 'shopops.nav.collapsed';
  var state = { store: null, collapsed: false };

  function enabledStores() { return STORES.filter(function (s) { return s.on; }); }
  function findStore(id) {
    for (var i = 0; i < STORES.length; i++) if (STORES[i].id === id) return STORES[i];
    return null;
  }

  function loadStore() {
    var id = null;
    try { id = localStorage.getItem(LS_STORE); } catch (e) {}
    var s = id ? findStore(id) : null;
    if (!s || !s.on) s = enabledStores()[0] || null;
    state.store = s;
    return s;
  }

  // ---------- 渲染外壳 ----------
  function navHTML(active) {
    var h = '';
    h += '<div class="nav-head">' +
         '<div class="nav-logo">工</div>' +
         '<div><div class="nav-name">电商工作台</div><div class="nav-sub">General Commerce</div></div>' +
         '</div>';
    h += '<div class="nav-scroll">';
    NAV.forEach(function (g) {
      h += '<div class="nav-group"><div class="nav-group-title">' + g.group + '</div>';
      g.items.forEach(function (it) {
        var cls = 'nav-item' + (it.id === active ? ' active' : '');
        var attrs = it.ext ? ' target="_blank" rel="noopener" title="外部站点，新窗口打开"' : '';
        h += '<a class="' + cls + '" href="' + it.href + '"' + attrs + '>' +
             '<span class="ic">' + it.ic + '</span>' +
             '<span class="label">' + it.label + '</span>' +
             (it.ext ? '<span class="ext">↗</span>' : '') +
             '</a>';
      });
      h += '</div>';
    });
    h += '</div>';
    h += '<div class="nav-foot"><button class="nav-collapse" id="navToggle" title="收起 / 展开左栏">' +
         '<span>◀ 收起左栏</span></button></div>';
    return h;
  }

  function topbarHTML() {
    var s = state.store;
    return '' +
      '<div class="tb-brand"><b>电商工作台</b><span class="tb-env">LOCAL · 8790</span></div>' +
      '<div class="tb-spacer"></div>' +
      '<span class="chan-badge" title="未配置模型 Key：返回结构一致，但不是真实调用"><span class="dot"></span>演示模式</span>' +
      '<div class="store-pick" id="storePick">' +
        '<button class="store-btn" id="storeBtn">' +
          '<span class="flag" id="storeFlag">' + (s ? s.code : '--') + '</span>' +
          '<span class="alias" id="storeAlias">' + (s ? s.alias : '未选店铺') + '</span>' +
          '<span class="caret">▾</span>' +
        '</button>' +
        '<div class="store-menu" id="storeMenu">' +
          '<input class="store-search" id="storeSearch" placeholder="搜索店铺名称 / 别名 / 国家">' +
          '<div id="storeList"></div>' +
        '</div>' +
      '</div>' +
      '<div class="tb-actions">' +
        '<button class="btn ghost sm" id="tbRefresh">刷新</button>' +
      '</div>';
  }

  function renderShell() {
    var page = document.body.getAttribute('data-page') || '';
    var main = document.querySelector('main.page');
    if (!main) return;

    var layout = document.createElement('div');
    layout.className = 'layout';
    layout.innerHTML =
      '<aside id="nav">' + navHTML(page) + '</aside>' +
      '<div class="main-col">' +
        '<header class="topbar">' + topbarHTML() + '</header>' +
        '<div class="page-wrap"></div>' +
      '</div>';

    document.body.insertBefore(layout, document.body.firstChild);
    layout.querySelector('.page-wrap').appendChild(main);

    // 左栏收展
    try { state.collapsed = localStorage.getItem(LS_NAV) === '1'; } catch (e) {}
    if (state.collapsed) document.body.classList.add('nav-collapsed');
    var t = document.getElementById('navToggle');
    if (t) {
      t.addEventListener('click', function () {
        state.collapsed = !state.collapsed;
        document.body.classList.toggle('nav-collapsed', state.collapsed);
        try { localStorage.setItem(LS_NAV, state.collapsed ? '1' : '0'); } catch (e) {}
      });
    }

    // 刷新
    var rf = document.getElementById('tbRefresh');
    if (rf) rf.addEventListener('click', function () {
      toast('已重新载入当前页', 'ok');
      setTimeout(function () { location.reload(); }, 380);
    });

    bindStore();
    applyStoreTexts();
  }

  // ---------- 店铺选择器 ----------
  function bindStore() {
    var btn = document.getElementById('storeBtn');
    var menu = document.getElementById('storeMenu');
    var search = document.getElementById('storeSearch');
    var list = document.getElementById('storeList');
    if (!btn || !menu) return;

    function paint(kw) {
      var q = (kw || '').trim().toLowerCase();
      var rows = enabledStores().filter(function (s) {
        if (!q) return true;
        return (s.alias + s.name + s.country + s.code).toLowerCase().indexOf(q) >= 0;
      });
      if (!rows.length) { list.innerHTML = '<div class="store-none">没有匹配的启用店铺</div>'; return; }
      list.innerHTML = rows.map(function (s) {
        var sel = state.store && state.store.id === s.id;
        return '<div class="store-opt' + (sel ? ' sel' : '') + '" data-id="' + s.id + '">' +
               '<span class="flag" style="font:11px/1 var(--mono);color:var(--cyan);border:1px solid #264A4A;background:var(--cyan-soft);padding:3px 5px;border-radius:4px">' + s.code + '</span>' +
               '<span class="m"><b>' + s.alias + (s.test ? ' <span class="badge muted">测试</span>' : '') + '</b>' +
               '<small>' + s.name + ' · ' + s.country + '</small></span>' +
               (sel ? '<span class="ck">✓</span>' : '') + '</div>';
      }).join('');
      Array.prototype.forEach.call(list.querySelectorAll('.store-opt'), function (el) {
        el.addEventListener('click', function () { switchStore(el.getAttribute('data-id')); });
      });
    }

    btn.addEventListener('click', function (e) {
      e.stopPropagation();
      menu.classList.toggle('open');
      if (menu.classList.contains('open')) { paint(''); search.value = ''; search.focus(); }
    });
    search.addEventListener('input', function () { paint(search.value); });
    search.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        var first = list.querySelector('.store-opt');
        if (first) switchStore(first.getAttribute('data-id'));
      }
    });
    document.addEventListener('click', function (e) {
      if (!document.getElementById('storePick').contains(e.target)) menu.classList.remove('open');
    });
    paint('');
  }

  function switchStore(id) {
    var s = findStore(id);
    if (!s) return;
    state.store = s;
    try { localStorage.setItem(LS_STORE, s.id); } catch (e) {}
    document.getElementById('storeMenu').classList.remove('open');
    document.getElementById('storeFlag').textContent = s.code;
    document.getElementById('storeAlias').textContent = s.alias;
    applyStoreTexts();
    document.dispatchEvent(new CustomEvent('storechange', { detail: s }));
    toast('已切换到「' + s.alias + '」· ' + s.country + '，本页按该店铺重载', 'ok');
  }

  // 把 data-store="alias|country|alias-country" 的节点刷成当前店铺
  function applyStoreTexts() {
    var s = state.store;
    var map = {
      alias: s ? s.alias : '未选店铺',
      country: s ? s.country : '待补',
      'alias-country': s ? s.alias + ' · ' + s.country : '未选店铺'
    };
    Array.prototype.forEach.call(document.querySelectorAll('[data-store]'), function (el) {
      var k = el.getAttribute('data-store');
      if (map[k]) el.textContent = map[k];
    });
    if (!s) {
      Array.prototype.forEach.call(document.querySelectorAll('[data-need-store]'), function (el) {
        el.setAttribute('disabled', 'disabled');
      });
    }
  }

  // ---------- Toast ----------
  function toast(msg, kind, ms) {
    var stack = document.querySelector('.toast-stack');
    if (!stack) {
      stack = document.createElement('div');
      stack.className = 'toast-stack';
      document.body.appendChild(stack);
    }
    var el = document.createElement('div');
    el.className = 'toast ' + (kind || '');
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(function () {
      el.style.opacity = '0';
      el.style.transition = 'opacity .25s';
      setTimeout(function () { el.remove(); }, 260);
    }, ms || 3200);
  }

  // ---------- 弹窗 / 抽屉 ----------
  function openModal(id) {
    var m = document.getElementById(id);
    if (m) m.classList.add('open');
  }
  function closeModal(id) {
    var m = document.getElementById(id);
    if (m) m.classList.remove('open');
  }
  function openDrawer(id) {
    var d = document.getElementById(id);
    if (d) { d.classList.add('open'); }
    var mk = document.getElementById(id + 'Mask');
    if (mk) mk.classList.add('open');
  }
  function closeDrawer(id) {
    var d = document.getElementById(id);
    if (d) d.classList.remove('open');
    var mk = document.getElementById(id + 'Mask');
    if (mk) mk.classList.remove('open');
  }

  // 通用确认：opts{title, body, okText, danger, onOk}
  function confirmDlg(opts) {
    var host = document.getElementById('__confirm');
    if (!host) {
      host = document.createElement('div');
      host.id = '__confirm';
      host.className = 'mask';
      document.body.appendChild(host);
    }
    host.innerHTML =
      '<div class="modal" style="width:520px">' +
        '<div class="modal-hd"><h3>' + (opts.title || '确认') + '</h3>' +
          '<button class="x-close" data-x>×</button></div>' +
        '<div class="modal-bd" style="font-size:12.5px;color:var(--ink-2);line-height:1.7">' + (opts.body || '') + '</div>' +
        '<div class="modal-ft">' +
          '<button class="btn ghost" data-x>取消</button>' +
          '<button class="btn ' + (opts.danger ? 'danger' : 'primary') + '" data-ok>' + (opts.okText || '确认') + '</button>' +
        '</div>' +
      '</div>';
    host.classList.add('open');
    Array.prototype.forEach.call(host.querySelectorAll('[data-x]'), function (b) {
      b.addEventListener('click', function () { host.classList.remove('open'); });
    });
    host.querySelector('[data-ok]').addEventListener('click', function () {
      host.classList.remove('open');
      if (opts.onOk) opts.onOk();
    });
  }

  // ---------- 导出（原型只提示文件名） ----------
  function fakeExport(name) {
    var d = new Date();
    var p = function (n) { return String(n).padStart(2, '0'); };
    var stamp = d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '_' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds());
    toast('已导出 ' + name + '_' + stamp + '.csv（原型不落文件）', 'ok');
  }

  var Shell = {
    NAV: NAV,
    STORES: STORES,
    state: state,
    toast: toast,
    openModal: openModal,
    closeModal: closeModal,
    openDrawer: openDrawer,
    closeDrawer: closeDrawer,
    confirm: confirmDlg,
    export: fakeExport,
    currentStore: function () { return state.store; }
  };
  window.Shell = Shell;

  function boot() {
    loadStore();
    renderShell();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
