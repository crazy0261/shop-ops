/* 前端演示数据层（纯前端 mock）
 *
 * 作用：页面照常调 /api/v1/*，这里直接返回 mock-data.js 里的静态快照，
 *      不需要后端、不需要数据库，打开 HTML 就能点。
 * 范围：GET 读接口返回快照；写接口（POST/PUT/DELETE）返回成功回执，页面照常弹提示。
 * 关闭：地址栏加 ?live=1，或控制台执行 localStorage.setItem('wb_mock','0') 后刷新，
 *      即恢复真实后端请求。
 */
(function () {
  'use strict';

  var DATA = window.__MOCK_DATA__ || {};
  var MODE_KEY = 'wb_mock';
  var forcedLive =
    /[?&]live=1/.test(location.search) || localStorage.getItem(MODE_KEY) === '0';
  if (forcedLive) {
    console.info('[mock] 已按 ?live=1 / localStorage 关闭演示数据，走真实后端');
    return;
  }
  if (!Object.keys(DATA).length) {
    console.warn('[mock] 没读到 mock-data.js，跳过演示数据');
    return;
  }

  // 快照键是「不带参数的路径」，这里统一按 pathname 匹配
  var INDEX = {};
  Object.keys(DATA).forEach(function (path) {
    INDEX[path.replace(/\/+$/, '')] = DATA[path];
  });

  // 少数接口只返回对象、少数只返回数组；未命中时按路径猜个空壳，别让页面报错
  var OBJECT_HINT = /(overview|status|summary|stats|quota|config|connectors|calendar|facets|capabilities|autopilot|pnl|reconciliation|preflight|product_extra|brief|context|usage|rate|settings|health)/;

  function clone(value) {
    return value === undefined ? value : JSON.parse(JSON.stringify(value));
  }

  function reply(payload, status) {
    return new Response(JSON.stringify(payload), {
      status: status || 200,
      headers: { 'Content-Type': 'application/json; charset=utf-8' }
    });
  }

  function pathOf(input) {
    var url = typeof input === 'string' ? input : (input && input.url) || '';
    try {
      return new URL(url, location.origin).pathname.replace(/\/+$/, '');
    } catch (err) {
      return String(url).split('?')[0].replace(/\/+$/, '');
    }
  }

  // 详情类接口带 ?id= 时，也回落到同一路径的快照
  function lookup(path) {
    if (INDEX[path]) return INDEX[path];
    var trimmed = path.replace(/\/(detail|item)$/, '');
    return INDEX[trimmed] || null;
  }

  // ---- 演示态修正：让「找货源」能出样例结果，而不是停在上手引导 ----
  function demoConnectors() {
    var snap = INDEX['/api/v1/ops/connectors'];
    if (snap && snap.data && snap.data.ali1688) {
      var ali = snap.data.ali1688;
      ali.configured = true;
      ali.app_key = ali.app_key || 'demo-app-key';
      ali.access_token_present = true;
      ali.app_secret_present = true;
      ali.refresh_token_present = true;
      ali.demo_note = '演示数据：这里显示「已连接」，实际 .env 里没有任何凭证';
    }
  }
  demoConnectors();

  function offerRows() {
    var snap = INDEX['/api/v1/m1/offers'];
    return (snap && snap.data && snap.data.rows) || [];
  }

  // 搜索接口是 GET，快照里没有参数化结果，这里用候选池的样例货盘拼一份
  function searchResult(keyword) {
    var rows = offerRows();
    var q = (keyword || '').trim().toLowerCase();
    if (q) {
      var matched = rows.filter(function (row) {
        return String(row.title || '').toLowerCase().indexOf(q) >= 0 ||
          String(row.supplier_name || '').toLowerCase().indexOf(q) >= 0;
      });
      if (matched.length) rows = matched;
    }
    return {
      ok: true,
      data: {
        items: rows,
        total: rows.length,
        has_more: false,
        configured: true,
        api: 'demo.offer_search',
        fetched_at: new Date().toISOString(),
        note: '演示数据：样例货盘，不是实时 1688 结果',
        stats: { searched: rows.length, kept: rows.length }
      },
      meta: { mock: true }
    };
  }

  var nativeFetch = window.fetch.bind(window);

  // 首页顶部的「本机实时台账」读的是 /health，这里用系统状态快照替它
  function healthSnapshot() {
    var status = DATA['/api/v1/m0/system_status'];
    if (!status || !status.data) return null;
    var d = status.data;
    return {
      ok: true,
      version: d.version,
      db: d.db,
      llm: d.llm,
      worker: d.worker,
      config: d.config
    };
  }

  window.fetch = function (input, init) {
    var method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    var path = pathOf(input);

    if (path === '/health' && method === 'GET') {
      var health = healthSnapshot();
      if (health) return Promise.resolve(reply(health));
    }

    if (path.indexOf('/api/') !== 0) {
      return nativeFetch(input, init);
    }

    if (method === 'GET' && path === '/api/v1/ops/offer_search') {
      var query = '';
      try {
        query = new URL(typeof input === 'string' ? input : input.url, location.origin).searchParams.get('q') || '';
      } catch (err) {
        query = '';
      }
      return Promise.resolve(reply(searchResult(query)));
    }

    if (method === 'GET' && path === '/api/v1/ops/offer_detail_live') {
      var rows = offerRows();
      return Promise.resolve(reply({
        ok: true,
        data: { offer: rows[0] || null, configured: Boolean(rows.length), note: '演示数据' },
        meta: { mock: true }
      }));
    }

    // 选品定价「重新生成排名」：写接口要给完整批次回执，否则前端读 data.counts 会崩
    if (method === 'POST' && (path === '/api/v1/m3/selection_batch' || path === '/api/v1/m2/selection_batch')) {
      var snap = lookup('/api/v1/m3/selection_cards');
      var cards = (snap && snap.data) || [];
      var ranking = cards.map(function (c, i) {
        return {
          rank: i + 1, product_id: c.product_id, title: c.title, category_id: c.category_id,
          is_test: !!c.is_test, blocked_reason: c.blocked_reason || '', hard_gate: c.hard_gate || null,
          supplier_total: c.supplier_total, supplier_grade: c.supplier_grade,
          supplier_grade_label: c.supplier_grade_label, margin_pct: c.margin_pct,
          break_even_price: c.break_even_price, market_price: c.market_price,
          margin_score: c.margin_score, total: c.total, decision: c.decision, decision_label: c.decision_label
        };
      });
      ranking.sort(function (a, b) {
        return (a.decision === 'pass') - (b.decision === 'pass') ||
          (a.total === null) - (b.total === null) || (b.total || 0) - (a.total || 0);
      });
      ranking.forEach(function (r, i) { r.rank = i + 1; });
      var counts = { worth: 0, watch: 0, pass: 0 };
      ranking.forEach(function (r) { if (counts[r.decision] !== undefined) counts[r.decision] += 1; });
      return Promise.resolve(reply({
        ok: true,
        data: {
          run_id: 8, inputs_hash: 'demo-hash', engine_version: 'w5-2.0',
          weights: { margin: 45, competition: 30, content: 25 }, product_count: ranking.length,
          counts: counts, counts_label: { 值得做: counts.worth, 观察: counts.watch, 不做: counts.pass },
          ranking: ranking, demo_count: ranking.filter(function (r) { return r.is_test; }).length,
          missing_cost_count: 0, missing_market_count: 0, supplier_avg: 82.8,
          created_at: new Date().toISOString(), mock: true, simulated: true
        },
        meta: { mock: true, sandbox: true, note: '演示模式：排名来自静态快照，不落库' }
      }));
    }

    var hit = method === 'GET' ? lookup(path) : null;

    // 选品定价首屏：selection_run 快照的 summary 是空对象，补成和 batch 一致的批次摘要
    if (hit && method === 'GET' && path.replace(/^\/api\/v1\/m[23]\//, '') === 'selection_run') {
      var runSnap = clone(hit);
      var cardSnap = lookup('/api/v1/m3/selection_cards');
      var runCards = (cardSnap && cardSnap.data) || [];
      var runRank = runCards.map(function (c, i) {
        return {
          rank: i + 1, product_id: c.product_id, title: c.title, category_id: c.category_id,
          is_test: !!c.is_test, blocked_reason: c.blocked_reason || '', hard_gate: c.hard_gate || null,
          supplier_total: c.supplier_total, supplier_grade: c.supplier_grade,
          supplier_grade_label: c.supplier_grade_label, margin_pct: c.margin_pct,
          break_even_price: c.break_even_price, market_price: c.market_price,
          margin_score: c.margin_score, total: c.total, decision: c.decision, decision_label: c.decision_label
        };
      });
      var runCounts = { worth: 0, watch: 0, pass: 0 };
      runRank.forEach(function (r) { if (runCounts[r.decision] !== undefined) runCounts[r.decision] += 1; });
      runSnap.data.summary = {
        ranking: runRank, counts: runCounts, product_count: runRank.length,
        weights: { margin: 45, competition: 30, content: 25 },
        demo_count: runRank.filter(function (r) { return r.is_test; }).length,
        missing_cost_count: 0, missing_market_count: 0, supplier_avg: 82.8
      };
      return Promise.resolve(reply(runSnap));
    }

    if (hit) {
      return Promise.resolve(reply(clone(hit)));
    }

    if (method === 'GET') {
      var empty = OBJECT_HINT.test(path) ? {} : [];
      return Promise.resolve(
        reply({ ok: true, data: empty, meta: { mock: true, note: '演示数据未覆盖该接口' } })
      );
    }

    // 写接口：不落库，只回成功回执，保证按钮有反馈
    var body = {};
    try {
      body = JSON.parse((init && init.body) || '{}');
    } catch (err) {
      body = {};
    }
    return Promise.resolve(
      reply({
        ok: true,
        data: Object.assign({ mock: true, simulated: true }, body, { id: body.id || 1 }),
        meta: { mock: true, sandbox: true, note: '演示模式：写操作不会真正执行' }
      })
    );
  };

  // 缩略图走 /api/v1/.../asset_file 这类文件接口，演示模式下没有真实文件，
  // 这里把它们的 src 换成静态占位图（app/web/demo/*.svg），保证封面墙不空白。
  var DEMO_IMAGES = 8;
  var swapSeq = 0;

  function isFileRoute(src) {
    return typeof src === 'string' && /\/api\/v1\/[^?]*\?(.*)$/.test(src) &&
      /(asset|file|cover|thumb|image)/.test(src);
  }

  function patchImage(img) {
    if (!img || img.dataset.mockPatched) return;
    if (!isFileRoute(img.getAttribute('src'))) return;
    img.dataset.mockPatched = '1';
    swapSeq += 1;
    img.src = '/demo/demo_' + String((swapSeq % DEMO_IMAGES) + 1).padStart(2, '0') + '.svg';
  }

  function scanImages(root) {
    if (!root || !root.querySelectorAll) return;
    Array.prototype.forEach.call(root.querySelectorAll('img'), patchImage);
  }

  document.addEventListener('error', function (event) {
    var target = event.target;
    if (target && target.tagName === 'IMG') patchImage(target);
  }, true);

  function watchImages() {
    scanImages(document);
    if (!window.MutationObserver) return;
    new MutationObserver(function (records) {
      records.forEach(function (record) {
        Array.prototype.forEach.call(record.addedNodes || [], function (node) {
          if (node && node.tagName === 'IMG') patchImage(node);
          else scanImages(node);
        });
      });
    }).observe(document.documentElement, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', watchImages);
  } else {
    watchImages();
  }

  // 页面顶部给个轻提示，避免把演示数据当成真的
  function badge() {
    if (document.getElementById('wb-mock-badge')) return;
    var el = document.createElement('div');
    el.id = 'wb-mock-badge';
    el.textContent = '演示数据';
    el.title = '当前为前端写死的演示数据，不连接后端；加 ?live=1 可切回真实接口';
    el.style.cssText = [
      'position:fixed', 'right:14px', 'bottom:14px', 'z-index:9999',
      'padding:6px 12px', 'border-radius:999px', 'font:12px/1.6 -apple-system,Helvetica,Arial',
      'background:#181818', 'color:#f3eee4', 'opacity:.72', 'cursor:default',
      'letter-spacing:.04em', 'pointer-events:none'
    ].join(';');
    document.body.appendChild(el);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', badge);
  } else {
    badge();
  }

  console.info('[mock] 演示数据已启用：' + Object.keys(INDEX).length + ' 个接口走静态快照');
})();
