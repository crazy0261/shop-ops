import { api, renderTable, fmtTime, pill, showError, exportCsv, toast, escapeHtml, jsonBlock } from '/app.js';

const $ = (sel) => document.querySelector(sel);

const TEMPLATES = {
  'text.extract': { text: '实木边桌，MDF 贴皮，桌面 60x60cm，承重 50kg，净重 12kg', keys: ['material', 'dims', 'weight', 'load'] },
  'text.copy': { text: '产品：实木边桌；卖点：小户型友好、承重 50kg', target_lang: 'en', market: 'US' },
  'text.translate': { text: '实木边桌，承重 50 公斤', source_lang: 'zh', target_lang: 'en' },
  'text.audit': { text: 'Best table guaranteed 100%', market: 'US', lang: 'en' },
  'vision.describe': { images: ['https://example.com/table.jpg'], prompt: '描述这张商品图' },
  'vision.ocr': { images: ['https://example.com/label.jpg'] },
  'vision.compare': { images: ['https://example.com/a.jpg', 'https://example.com/b.jpg'], prompt: '比对两张图差异' },
  'image.gen': { prompt: 'oak side table, warm white background, soft daylight', size: '1024x1024', n: 1 },
  'image.edit': { prompt: 'replace tabletop with walnut veneer', images: ['https://example.com/old.jpg'] },
  'image.upscale': { prompt: 'upscale x2, keep texture', images: ['https://example.com/small.jpg'] },
  'video.gen': { prompt: '15s product video: slow pan around oak side table', images: ['https://example.com/table.jpg'], ratio: '9:16', duration: 15 },
  'video.analyze': { videos: ['https://example.com/ref.mp4'], prompt: '拆解钩子、镜头与卖点结构' },
  'video.storyboard': { prompt: '20 秒大件家具短视频分镜', target_lang: 'en' },
  'audio.tts': { text: 'Hello, this is the workbench demo.', voice: 'female' },
  'audio.asr': { audio_path: '/absolute/path/to/audio.mp3' },
  'text.classify': { text: '折叠收纳凳，PP 材质，家用', taxonomy: ['家居', '收纳'] },
  'text.review': { text: 'This storage bench holds up to 50 kg.', rules: ['no absolute claims'] },
  'vision.tag': { images: ['https://example.com/table.jpg'], prompt: '打标签' },
  'vision.qa': { images: ['https://example.com/table.jpg'], prompt: '按六项 QA 给建议' },
  'publish.copy': { title: 'Foldable storage bench', market: 'US', target_lang: 'en' },
  'finance.explain': { revenue: '1200.00', cost: '800.00', platform_fee: '60.00' },
  'selection.score': { product_id: 1, costs: { purchase: '0.82' }, market_price: '9.99' },
  'listing.title': { title: '折叠收纳凳', target_lang: 'en', market: 'US' },
  'listing.bullets': { fields: { material: 'PP', load_g: 50000 }, target_lang: 'en' },
  'video.script': { product: '折叠收纳凳', duration: 20, target_lang: 'en' },
  'image.prompt': { product: '折叠收纳凳', scene: 'warm white studio', ratio: '1:1' },
  'video.prompt': { product: '折叠收纳凳', shots: 6, ratio: '9:16', duration: 15 },
  'content.qa': { script: 'demo script', checks: ['fact', 'language', 'ai_disclosure'] },
  'insight.diagnose': { metrics: { views: 1200, orders: 8, gmv: '160.00' } },
  'insight.daily_report': { date: '2026-01-15', metrics: { views: 1200, orders: 8 } },
  'category.match': { title: 'Foldable storage bench', tree: ['Home', 'Storage'] },
  'compliance.check': { kind: 'listing_text', text: 'Foldable storage bench, PP' },
};

let metaByType = {};

function currentType() { return $('#task-type').value; }

function fillTemplate() {
  const type = currentType();
  const meta = metaByType[type] || {};
  $('#cap-hint').textContent = `capability=${meta.capability || '—'} · model=${meta.model || '—'}${meta.mock ? ' · mock' : ''}`;
  $('#payload').value = JSON.stringify(TEMPLATES[type] || {}, null, 2);
}

async function runOne() {
  let payload;
  try {
    payload = JSON.parse($('#payload').value || '{}');
  } catch (err) {
    toast(`payload 不是合法 JSON：${err.message}`, 'bad');
    return;
  }
  const btn = $('#run');
  btn.disabled = true;
  try {
    const body = await api('/api/v1/m0/llm_run', { method: 'POST', body: { task_type: currentType(), payload } });
    const r = body.data;
    $('#result-meta').innerHTML = [
      `<span>model=<b>${escapeHtml(r.model)}</b></span>`,
      `<span>latency=${escapeHtml(r.latency_ms)} ms</span>`,
      `<span>tokens=${escapeHtml(r.usage?.input_tokens ?? 0)}/${escapeHtml(r.usage?.output_tokens ?? 0)}</span>`,
      `<span>${r.mock ? pill('MOCK · 演示', 'warn') : pill('LIVE', 'ok')}</span>`,
    ].join('');
    jsonBlock($('#result'), r);
    if (r.mock) toast('演示模式：这条返回是占位结构，不是真实模型输出', '');
    loadCalls();
  } catch (err) {
    $('#result-meta').innerHTML = `<span>${escapeHtml(err.code || 'ERROR')}</span>`;
    showError($('#result'), err, '调用失败');
    loadCalls();
  } finally {
    btn.disabled = false;
  }
}

async function runAll() {
  const count = Object.keys(metaByType).length;
  if (!confirm(`将依次调用 ${count} 种 task_type；真实通道会消耗额度，确定继续？`)) return;
  const btn = $('#run-all');
  btn.disabled = true;
  const lines = [];
  let pass = 0;
  for (const [type, meta] of Object.entries(metaByType)) {
    try {
      const body = await api('/api/v1/m0/llm_run', { method: 'POST', body: { task_type: type, payload: TEMPLATES[type] || {} } });
      pass += 1;
      lines.push(`${type.padEnd(18)} ok   ${body.data.model} ${body.data.latency_ms}ms`);
    } catch (err) {
      lines.push(`${type.padEnd(18)} FAIL ${err.code} ${err.message}`);
    }
  }
  btn.disabled = false;
  $('#result-meta').innerHTML = `<span>批量：${pass}/${count} 成功</span><span>${metaByType[Object.keys(metaByType)[0]]?.mock ? pill('MOCK · 演示', 'warn') : pill('LIVE', 'ok')}</span>`;
  const pre = document.createElement('pre');
  pre.className = 'code';
  pre.textContent = lines.join('\n');
  $('#result').innerHTML = '';
  $('#result').appendChild(pre);
  loadCalls();
  toast(`批量完成：${pass}/${count} 成功`, pass === count ? 'ok' : 'bad');
}

async function loadCalls() {
  try {
    const body = await api('/api/v1/m0/llm_calls?size=10');
    renderTable($('#calls-table'), [
      { header: '时间', render: (r) => escapeHtml(fmtTime(r.created_at)) },
      { header: 'task_type', render: (r) => `<span class="mono">${escapeHtml(r.task_type)}</span>` },
      { header: '模型', render: (r) => escapeHtml(r.model) },
      { header: 'tokens', render: (r) => `${escapeHtml(r.input_tokens)}/${escapeHtml(r.output_tokens)}` },
      { header: '耗时ms', render: (r) => escapeHtml(r.latency_ms) },
      { header: '结果', render: (r) => (r.ok ? pill('ok', 'ok') : pill('fail', 'bad')) },
    ], body.data || [], '还没有调用记录。');
  } catch (err) {
    showError($('#calls-table'), err, '账单读取失败');
  }
}

async function init() {
  try {
    const body = await api('/api/v1/m0/llm_task_types');
    const list = body.data.task_types || [];
    metaByType = Object.fromEntries(list.map((item) => [item.task_type, item]));
    $('#task-type').innerHTML = list.map((item) => `<option value="${escapeHtml(item.task_type)}">${escapeHtml(item.task_type)}　·　${escapeHtml(item.capability)}</option>`).join('');
    fillTemplate();
    const health = body.data.health || {};
    $('#meta').textContent = `${health.mode} · ${list.length} 种 · key ${health.key_present ? 'present' : 'absent'}`;
    if (health.mock) {
      $('#mock-notice').innerHTML = `<div class="alert warn"><span class="ttl">演示模式（mock）</span>未配置 ARK_API_KEY：返回结构与真实一致，model 会标 mock，不产生费用也不假装调通。</div>`;
    } else if (!Object.values(health.models_configured || {}).every(Boolean)) {
      $('#mock-notice').innerHTML = `<div class="alert warn"><span class="ttl">模型 ID 未配全</span>缺少能力的任务会抛 E_LLM_CONFIG；在 .env 补齐 ARK_MODEL_* 后重启。</div>`;
    }
    loadCalls();
  } catch (err) {
    showError($('#result'), err, '初始化失败');
  }
}

$('#task-type').addEventListener('change', fillTemplate);
$('#reset').addEventListener('click', fillTemplate);
$('#run').addEventListener('click', runOne);
$('#run-all').addEventListener('click', runAll);
$('#refresh-calls').addEventListener('click', loadCalls);
$('#export-calls').addEventListener('click', () => exportCsv('llm_calls'));
init();
