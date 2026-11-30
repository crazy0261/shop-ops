import { api, esc, n, toast, table, chip } from './p4p5-common.js';

const $ = (id) => document.getElementById(id);
const state = { cases: [], patterns: [], items: new Map(), allItems: [] };

function credibilityLabel(value) {
  if (String(value).includes('no_frame_review')) return '规则推断 · 未逐帧审看';
  return value || '—';
}

function renderPatterns(rows) {
  const cols = [
    { label: '规律', render: r => `<strong>${esc(r.name)}</strong>` },
    { label: '定义', render: r => `<span style="max-width:320px;display:inline-block">${esc(r.definition)}</span>` },
    { label: '支持数', render: r => `<span class="mono">${n(r.support_count)}</span>`, cls: 'num' },
    { label: '中位播放', render: r => n((r.median_metrics || {}).plays), cls: 'num' },
    { label: '中位点赞', render: r => n((r.median_metrics || {}).likes), cls: 'num' },
    { label: '中位时长', render: r => r.median_metrics && r.median_metrics.duration_s != null ? `${Number(r.median_metrics.duration_s).toFixed(1)}s` : '—', cls: 'num' },
    { label: '可信级别', render: r => chip(credibilityLabel(r.credibility), 'warn') },
  ];
  table($('pattern-table'), cols, rows, '还没有跨案例规律');
}

function renderCases(rows) {
  if (!rows.length) {
    $('case-list').innerHTML = '<p class="mini">还没有案例。先回采集台同步公开快照。</p>';
    return;
  }
  $('case-list').innerHTML = rows.map(c => {
    const item = state.items.get(Number(c.video_item_id)) || {};
    const structure = (c.structure || []).map(s => `<li><span class="mono">${esc(s.range || '—')}</span> · ${esc(s.job || '—')}${s.evidence ? `<div class="muted">${esc(String(s.evidence).slice(0, 160))}</div>` : ''}</li>`).join('');
    const selling = (c.selling_points || []).map(s => `<li><strong>${esc(s.point || '—')}</strong>：${esc(s.value == null ? '—' : (typeof s.value === 'object' ? JSON.stringify(s.value) : s.value))} <span class="muted">（${esc(s.source || '—')}）</span></li>`).join('');
    const evidence = (c.evidence || []).map(e => `<li><span class="mono">${esc(e.kind || '—')}</span>：${esc(typeof e.value === 'object' ? JSON.stringify(e.value) : e.value)}</li>`).join('');
    const url = item.url ? `<a class="btn ghost xs" href="${esc(item.url)}" target="_blank" rel="noopener">打开原片</a>` : '';
    return `<article class="p4-case">
      <h3>#${esc(c.id)} ${esc(c.title || '未命名样本')}</h3>
      <p class="quote">“${esc(c.hook || '—')}”</p>
      <div class="meta">
        ${chip(`video_item ${c.video_item_id || '—'}`)}
        ${chip(credibilityLabel(c.credibility), 'warn')}
        ${c.score != null ? chip(`score ${Number(c.score).toFixed(2)}`) : ''}
        ${item.plays != null ? chip(`播放 ${n(item.plays)}`) : ''}
        ${item.duration_s != null ? chip(`${Number(item.duration_s).toFixed(1)}s`) : ''}
      </div>
      <div class="section"><div class="label">结构（规则推断）</div><ul>${structure || '<li>—</li>'}</ul></div>
      <div class="section"><div class="label">卖点</div><ul>${selling || '<li>—</li>'}</ul></div>
      <div class="section"><div class="label">证据</div><ul>${evidence || '<li>—</li>'}</ul></div>
      <div class="section"><div class="label">CTA</div><p class="mini">${esc(c.cta || '—')}</p></div>
      <div class="p4-actions" style="margin-top:8px">
        ${url}
        <button class="btn ghost xs copy-hook" type="button" data-hook="${esc(c.hook || '')}">复制钩子结构</button>
      </div>
    </article>`;
  }).join('');
  $('case-meta').textContent = `${rows.length} 条 · 按 score 排序`;
}

function renderEvidenceNote() {
  const total = state.allItems.length;
  const missingCover = state.allItems.filter(x => !x.cover_path).length;
  const withUrl = state.allItems.filter(x => x.url).length;
  $('evidence-note').innerHTML = `<div class="p4-json">样本 ${n(total)} 条；有公开链接 ${n(withUrl)} 条；缺本地封面 ${n(missingCover)} 条。
案例 ${n(state.cases.length)} 条；逐帧审看 0 条；没有字幕/口播原文，因此不生成“逐字稿”。
缺口：公开快照没有逐帧画面，CTA 与结构只能按标题/商品卡/时长规则推断。
数据质量：公开快照存在标题与商品卡不一致（如案例 #2），原样展示，不修正、不推断。
边界：reference_only；原片不复用，不二创搬运。</div>`;
}

async function boot() {
  try {
    const [cases, patterns, itemsResp] = await Promise.all([
      api('/api/v1/m6/video_cases'),
      api('/api/v1/m6/patterns'),
      api('/api/v1/m6/video_items?page=1&size=200'),
    ]);
    state.cases = cases;
    state.patterns = patterns;
    state.allItems = itemsResp || [];
    state.items = new Map(state.allItems.map(x => [Number(x.id), x]));
    $('kpi-cases').textContent = n(cases.length);
    $('kpi-patterns').textContent = n(patterns.length);
    const top = state.allItems.reduce((m, x) => Math.max(m, Number(x.plays || 0)), 0);
    $('kpi-top-plays').textContent = n(top);
    renderPatterns(patterns);
    renderCases(cases);
    renderEvidenceNote();
  } catch (err) { toast(err.message, 'error'); }
}

$('case-list').addEventListener('click', async (e) => {
  const btn = e.target.closest('.copy-hook');
  if (!btn) return;
  const text = btn.dataset.hook || '';
  try {
    await navigator.clipboard.writeText(text);
    toast('钩子结构已复制；请改写成自己的商品事实，不要照搬原句');
  } catch (err) {
    toast('浏览器没给剪贴板权限；可直接选中文本复制', 'error');
  }
});

boot();
