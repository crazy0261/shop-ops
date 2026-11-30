import { api, apiEnvelope, esc, n, toast, chip, statusChip } from './p4p5-common.js';

const $ = (id) => document.getElementById(id);
const STAGES = [
  ['brief', '需求'], ['direction', '方向'], ['prompt', '提示词'], ['qc', '质检'],
  ['generate', '生成'], ['return', '回传'], ['review', '诊断'], ['publish', '发布'],
];
const STAGE_LABEL = Object.fromEntries([...STAGES, ['done', '已完成']]);
const state = { list: [], detail: null, selectedId: 0, stage: '', status: {} };

function stageTrack(stage) {
  const order = STAGES.map(x => x[0]);
  const idx = order.indexOf(stage === 'done' ? 'publish' : stage);
  return `<div class="p4-track">${STAGES.map(([key, label], i) => {
    let cls = '';
    if (stage === 'done' || i < idx) cls = 'done';
    else if (i === idx) cls = 'active';
    return `<div class="p4-track-step ${cls}"><div class="n">${String(i + 1).padStart(2, '0')}</div><div class="t">${label}</div><div class="o">${i === idx ? '当前' : (cls === 'done' ? '完成' : '未到')}</div></div>`;
  }).join('')}</div>`;
}

function selectedDirection(p) {
  return (p.directions || []).find(d => Number(d.selected) === 1) || null;
}

function dirsHtml(p) {
  const current = p.stage;
  return `<div class="p4-dir-grid">${(p.directions || []).map(d => `
    <div class="p4-dir ${Number(d.selected) ? 'selected' : ''}">
      <h4>${esc(d.title)} ${Number(d.selected) ? chip('已选', 'ok') : ''}</h4>
      <p>${esc(d.concept)}</p>
      <p class="hook">钩子：${esc(d.hook)}</p>
      <p class="score">score ${Number(d.score || 0).toFixed(2)} · ${esc(d.rationale || '')}</p>
      <div class="p4-json" style="max-height:110px">${esc((d.story || []).join(' → '))}</div>
      <p class="mini" style="margin-top:5px">${esc(d.product_value || '')}</p>
      ${current === 'brief' || current === 'direction' ? `<button class="btn xs" style="margin-top:7px" data-select-direction="${d.id}">选这个方向</button>` : ''}
    </div>`).join('')}</div>`;
}

function promptsHtml(p) {
  const prompts = p.prompts || [];
  if (!prompts.length) return '<p class="mini">还没有 prompt。选方向后写 v1；质检 must-fix 未清零不能进生成。</p>';
  return `<div style="overflow:auto"><table class="p4-table"><thead><tr>
    <th>版本</th><th>状态</th><th>时长 / 比例</th><th>变更</th><th>上一版</th><th>校验</th><th>创建</th>
    </tr></thead><tbody>${prompts.map(v => `<tr>
      <td class="mono">v${v.version_no}</td>
      <td>${statusChip(v.status)}</td>
      <td class="mono">${esc(String(v.duration_s || '—'))}s / ${esc(v.ratio || '—')}</td>
      <td>${esc(v.change_note || '—')}</td>
      <td class="mono">${v.previous_version_id ? `#${v.previous_version_id}` : '—'}</td>
      <td>${v.checks && Object.keys(v.checks).length ? `${v.checks.guard && v.checks.guard.pass ? chip('guard pass', 'ok') : chip('guard fail', 'bad')}` : '未跑'}</td>
      <td class="muted">${esc((v.created_at || '').slice(0, 16).replace('T', ' '))}</td>
    </tr>`).join('')}</tbody></table></div>`;
}

function checksHtml(p) {
  const checks = p.checks || [];
  if (!checks.length) return '<p class="mini">还没有质检记录。</p>';
  return checks.slice(0, 3).map(c => `<div class="p4-note ${c.passed ? 'ok' : 'danger'}">
    <strong>#${c.id} ${c.passed ? '通过' : '未通过'}</strong> · prompt #${c.prompt_id} · must_fix=${n(c.must_fix)} · issues=${n((c.issues || []).length)}
    ${(c.issues || []).length ? `<ul style="margin:5px 0 0;padding-left:16px">${c.issues.map(i => `<li><span class="mono">${esc(i.severity)}</span> · ${esc(i.section)}：${esc(i.evidence)} → ${esc(i.recommendation || '')}</li>`).join('')}</ul>` : ''}
  </div>`).join('');
}

function videosHtml(p) {
  const videos = p.videos || [];
  if (!videos.length) return '<p class="mini">还没有回传记录。</p>';
  return videos.map(v => `<div class="p4-note ${v.status === 'valid' ? 'ok' : 'danger'}">
    <strong>${esc(v.filename || '—')}</strong> ${statusChip(v.status)}
    ${v.blocked_reason ? ` · <span class="mono">${esc(v.blocked_reason)}</span>` : ''}
    <div class="mini mono" style="margin-top:4px">${esc(v.sha256 || '')} · ${v.width || '—'}×${v.height || '—'} · ${v.duration_s == null ? '—' : Number(v.duration_s).toFixed(2) + 's'} · 水印 ${esc(v.watermark_status || '—')}</div>
    ${v.first_frame_path ? `<div class="mini">首帧：<span class="mono">${esc(v.first_frame_path)}</span></div>` : ''}
  </div>`).join('');
}

function eventsHtml(p) {
  const events = p.events || [];
  return `<div style="max-height:220px;overflow:auto">${events.map(e => `<div class="mini" style="padding:4px 0;border-bottom:1px solid #ece8de">
    <span class="mono">${esc((e.created_at || '').slice(0, 16).replace('T', ' '))}</span>
    ${esc(e.event_type)} <span class="muted">${esc(e.from_stage || '—')} → ${esc(e.to_stage || '—')} · ${esc(e.actor || '—')}</span>
  </div>`).join('')}</div>`;
}

function detailHtml(p) {
  const gen = (p.generations || [])[0];
  const validVideo = (p.videos || []).find(v => v.status === 'valid');
  const spec = p.spec || {};
  const latestPrompt = (p.prompts || [])[0];
  return `
    ${stageTrack(p.stage)}
    <div class="toolbar" style="margin-bottom:10px">
      ${statusChip(p.stage, 'warn')} ${statusChip(p.status)}
      <span class="hint">owner：${esc(p.owner || '—')} · 下一步：${esc(p.next_action || '—')}</span>
      <div class="spacer"></div>
      <span class="mono mini">prompt #${p.prompt_id || '—'} · video #${p.video_id || '—'}</span>
    </div>
    ${p.blocked_reason ? `<div class="p4-note danger"><strong>blocked_reason：</strong><code>${esc(p.blocked_reason)}</code>。停在本段，不自动往下跳。</div>` : ''}

    <div class="p4-note">
      <strong>${esc(p.product_title || '—')}</strong> · ${esc(p.production_code)} · 批次 ${esc(p.batch_id || '—')}<br>
      受众 ${esc(spec.audience || '—')} · 场景 ${esc(spec.scene || '—')} · 卖点 ${esc(spec.selling_point || '—')} · ${esc(String(spec.duration_s || '—'))}s / ${esc(spec.ratio || '—')} · 预算 ${esc(String(spec.budget_points || '—'))} 点
    </div>

    <h3 style="margin:14px 0 7px">01 方向 · 3 个并存</h3>
    ${dirsHtml(p)}

    <h3 style="margin:16px 0 7px">02 提示词 · 版本链</h3>
    ${promptsHtml(p)}
    ${p.stage === 'prompt' || p.stage === 'qc' ? `
      <form class="p4-form" id="prompt-form" style="margin-top:9px">
        <div class="field full"><label for="prompt-text">prompt 文本（留空则按方向与商品事实生成）</label><textarea id="prompt-text" placeholder="钩子 / 演示 / 卖点 / CTA"></textarea></div>
        <div class="field"><label for="prompt-hook">钩子</label><input id="prompt-hook" placeholder="POV: ..." /></div>
        <div class="field"><label for="prompt-cta">CTA（可故意留空看 QC 拦截）</label><input id="prompt-cta" placeholder="Tap the product card to check the size chart." /></div>
        <div class="field full"><label for="prompt-note">变更说明</label><input id="prompt-note" placeholder="v2 收紧 CTA" /></div>
        <div class="actions"><button class="btn" type="submit">新建 prompt 版本</button><button class="btn ghost" type="button" id="run-qc">跑质检</button></div>
      </form>` : ''}

    <h3 style="margin:16px 0 7px">03 质检 · must-fix 清零才放行</h3>
    ${checksHtml(p)}
    ${p.stage === 'qc' ? `<form class="p4-form" id="qc-form" style="margin-top:9px">
      <div class="field"><label for="qc-by">确认人</label><input id="qc-by" value="demo_operator" /></div>
      <div class="field"><label>&nbsp;</label><button class="btn" type="submit">确认 QC 并进生成</button></div>
    </form>` : ''}

    <h3 style="margin:16px 0 7px">04 生成 · 外部任务卡</h3>
    ${gen ? `<div class="p4-note"><strong>${esc(gen.channel)}</strong> · ${esc(gen.project_url)} · ${n(gen.budget_points)} 点 ${statusChip(gen.status)}<div class="mini mono">提交 ${esc((gen.submitted_at || '').slice(0, 16))}</div></div>` : '<p class="mini">还没有生成任务卡。</p>'}
    ${p.stage === 'generate' ? `<form class="p4-form" id="generation-form" style="margin-top:9px">
      <div class="field"><label for="gen-budget">点数（≤ brief 预算）</label><input id="gen-budget" type="number" value="${esc(String(spec.budget_points || 60))}" /></div>
      <div class="field"><label for="gen-channel">通道</label><input id="gen-channel" value="external_video_tool" /></div>
      <div class="field full"><label for="gen-project">外部工具项目链接（必须真实粘贴）</label><input id="gen-project" value="sandbox://external-generation/${esc(p.production_code)}" /></div>
      <div class="actions"><button class="btn" type="submit">提交生成任务卡</button></div>
    </form>` : ''}

    <h3 style="margin:16px 0 7px">05 回传 · ffprobe 校验</h3>
    ${videosHtml(p)}
    ${p.stage === 'return' ? `<form class="p4-form" id="return-form" style="margin-top:9px">
      <div class="field full"><label for="return-file">MP4 / MOV 文件</label><input id="return-file" type="file" accept="video/mp4,video/quicktime,.mp4,.mov,.m4v" /></div>
      <div class="field"><label for="return-watermark">水印人工确认</label><select id="return-watermark"><option value="absent">确认画面无第三方水印（absent）</option><option value="present">发现第三方水印（present）</option></select></div>
      <div class="field"><label>&nbsp;</label><label class="mini"><input type="checkbox" id="return-checked" /> 我已逐帧看过首帧/水印</label></div>
      <div class="actions"><button class="btn" type="submit">回传并校验</button></div>
    </form>
    <p class="mini" style="margin-top:6px">时长 ±2s、短边 ≥540px / 长边 ≥960px、比例 9:16 / 1:1 / 16:9；不过就落 <code>blocked_reason</code> 并停在 return。</p>` : ''}

    <h3 style="margin:16px 0 7px">06 诊断 · 人判定</h3>
    ${(p.diagnoses || []).length ? (p.diagnoses || []).map(d => `<div class="p4-note ${d.verdict === 'pass' ? 'ok' : 'danger'}"><strong>${esc(d.verdict)}</strong> · ${esc(d.summary || '')}<div class="mini">${esc((d.created_at || '').slice(0, 16))}</div></div>`).join('') : '<p class="mini">还没有诊断记录。</p>'}
    ${p.stage === 'review' ? `<form class="p4-form" id="review-form" style="margin-top:9px">
      <div class="field full"><label for="review-summary">诊断摘要</label><input id="review-summary" value="逐条看过；按结构与商品事实判定" /></div>
      <div class="field"><label for="review-category">返工问题分类</label><input id="review-category" value="structure" /></div>
      <div class="field"><label for="review-issue">返工问题（不填则只能通过）</label><input id="review-issue" placeholder="例如：首帧没有商品，钩子不成立" /></div>
      <div class="actions"><button class="btn" type="button" id="review-pass">通过，进发布</button><button class="btn ghost" type="button" id="review-rework">返工到 prompt</button></div>
    </form>` : ''}

    <h3 style="margin:16px 0 7px">07 发布 · 交接</h3>
    ${p.stage === 'publish' ? `<form class="p4-form" id="handoff-form">
      <div class="field"><label for="handoff-account">TikTok 账号</label><input id="handoff-account" value="demo_us_01" /></div>
      <div class="field"><label for="handoff-schedule">排期（本地时区）</label><input id="handoff-schedule" type="datetime-local" value="2026-01-15T18:00" /></div>
      <div class="field full"><label for="handoff-caption">文案</label><input id="handoff-caption" value="${esc(latestPrompt && latestPrompt.sections ? (latestPrompt.sections.hook || '') : '')}" /></div>
      <div class="actions"><button class="btn" type="submit">送到发布工作台</button></div>
    </form>` : '<p class="mini">诊断通过后，这里出现“送到发布工作台”。</p>'}
    ${validVideo ? `<div class="mini" style="margin-top:7px">合格成片：<span class="mono">${esc(validVideo.path)}</span></div>` : ''}

    <h3 style="margin:16px 0 7px">08 事件留痕</h3>
    ${eventsHtml(p)}
  `;
}

function renderDetail() {
  const p = state.detail;
  if (!p) {
    $('detail-title').textContent = '生产单详情';
    $('detail-code').textContent = '—';
    $('detail-body').innerHTML = '<div class="p4-note">还没有选中生产单。队列为空时，先从商品档案/生产需求建单。</div>';
    return;
  }
  $('detail-title').textContent = p.title || '生产单';
  $('detail-code').textContent = `${p.production_code || ''} · ${p.product_title || ''}`;
  $('detail-body').innerHTML = detailHtml(p);
}

function renderList() {
  const rows = state.list;
  if (!rows.length) {
    $('production-list').innerHTML = '<div class="p4-note" style="border:0;margin:10px">还没有生产单。</div>';
    return;
  }
  $('production-list').innerHTML = rows.map(p => `<button class="p4-prod-item ${Number(p.id) === state.selectedId ? 'active' : ''}" data-production="${p.id}">
    <span class="code">${esc(p.production_code || '—')}</span>
    <span class="ttl">${esc(p.title || p.product_title || '—')}</span>
    <span class="meta">${esc(STAGE_LABEL[p.stage] || p.stage)} · ${esc(p.status || '—')} · ${esc(String(p.next_action || ''))}</span>
  </button>`).join('');
}

async function loadStatus() {
  const s = await api('/api/v1/m6/studio_status');
  state.status = s;
  $('kpi-productions').textContent = n(s.productions);
  $('kpi-prompts').textContent = n(s.prompts);
  $('kpi-videos').textContent = n(s.videos);
  $('kpi-blocked').textContent = n(s.blocked);
}

async function loadList(selectId) {
  const q = new URLSearchParams({ page: '1', size: '100' });
  if (state.stage) q.set('stage', state.stage);
  const payload = await apiEnvelope(`/api/v1/m6/productions?${q}`);
  const rows = payload.data;
  state.list = rows;
  if (selectId) state.selectedId = selectId;
  else if (!state.selectedId || !rows.some(p => Number(p.id) === state.selectedId)) state.selectedId = rows[0] ? Number(rows[0].id) : 0;
  renderList();
  if (state.selectedId) await loadDetail(state.selectedId);
  else { state.detail = null; renderDetail(); }
}

async function loadDetail(id) {
  state.detail = await api(`/api/v1/m6/production?id=${id}`);
  state.selectedId = Number(id);
  renderList();
  renderDetail();
}

async function refresh(id) {
  await loadStatus();
  await loadList(id || state.selectedId);
}

$('production-list').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-production]');
  if (!btn) return;
  loadDetail(Number(btn.dataset.production)).catch(err => toast(err.message, 'error'));
});

$('stage-filter').addEventListener('change', () => {
  state.stage = $('stage-filter').value;
  loadList().catch(err => toast(err.message, 'error'));
});


$('detail-body').addEventListener('click', async (e) => {
  const dirBtn = e.target.closest('[data-select-direction]');
  if (dirBtn && state.detail) {
    try {
      await api('/api/v1/m6/direction_select', { method: 'POST', body: { production_id: state.detail.id, direction_id: Number(dirBtn.dataset.selectDirection) } });
      toast('方向已选，进入提示词段');
      await refresh();
    } catch (err) { toast(err.message, 'error'); }
    return;
  }
  if (e.target.id === 'run-qc' && state.detail) {
    try {
      const r = await api('/api/v1/m6/prompt_check', { method: 'POST', body: { production_id: state.detail.id } });
      toast(`质检完成：must_fix=${r.must_fix}，${r.passed ? '通过' : '未通过'}`);
      await refresh();
    } catch (err) { toast(err.message, 'error'); }
    return;
  }
  if (e.target.id === 'review-pass' && state.detail) {
    try {
      await api('/api/v1/m6/video_review', { method: 'POST', body: { production_id: state.detail.id, verdict: 'pass', summary: $('review-summary').value || '通过' } });
      toast('诊断通过，进入发布段');
      await refresh();
    } catch (err) { toast(err.message, 'error'); }
    return;
  }
  if (e.target.id === 'review-rework' && state.detail) {
    const issue = $('review-issue').value.trim();
    if (!issue) return toast('返工必须写一条问题', 'error');
    try {
      await api('/api/v1/m6/video_review', { method: 'POST', body: {
        production_id: state.detail.id, verdict: 'rework', summary: $('review-summary').value || '返工',
        issues: [{ category: $('review-category').value || 'other', issue, decision: 'rework', note: '页面人工录入' }],
      } });
      toast('已返工回 prompt；两次返工会 blocked');
      await refresh();
    } catch (err) { toast(err.message, 'error'); }
  }
});

$('detail-body').addEventListener('submit', async (e) => {
  e.preventDefault();
  const id = state.detail && state.detail.id;
  if (!id) return;
  const form = e.target;
  try {
    if (form.id === 'prompt-form') {
      await api('/api/v1/m6/prompt_create', { method: 'POST', body: {
        production_id: id,
        prompt_text: $('prompt-text').value.trim(),
        hook: $('prompt-hook').value.trim(),
        cta: $('prompt-cta').value,
        change_note: $('prompt-note').value.trim() || '页面新建',
      } });
      toast('新 prompt 版本已落库');
      await refresh();
    } else if (form.id === 'qc-form') {
      await api('/api/v1/m6/qc_confirm', { method: 'POST', body: { production_id: id, confirmed_by: $('qc-by').value.trim() } });
      toast('QC 已确认，进入生成段');
      await refresh();
    } else if (form.id === 'generation-form') {
      await api('/api/v1/m6/generation_submit', { method: 'POST', body: {
        production_id: id,
        budget_points: Number($('gen-budget').value),
        channel: $('gen-channel').value.trim(),
        project_url: $('gen-project').value.trim(),
      } });
      toast('生成任务卡已提交，等待回传');
      await refresh();
    } else if (form.id === 'return-form') {
      const file = $('return-file').files[0];
      if (!file) return toast('先选择 MP4/MOV 文件', 'error');
      const fd = new FormData();
      fd.append('production_id', String(id));
      fd.append('file', file);
      fd.append('filename', file.name);
      fd.append('watermark_checked', $('return-checked').checked ? '1' : '0');
      fd.append('watermark_result', $('return-watermark').value);
      const r = await api('/api/v1/m6/video_return', { method: 'POST', body: fd });
      if (r.blocked) toast(`回传被拦：${r.blocked_reason}；停在 return`, 'error');
      else toast('回传通过校验，进入诊断段');
      await refresh();
    } else if (form.id === 'handoff-form') {
      const r = await api('/api/v1/m6/production_publish_handoff', { method: 'POST', body: {
        production_id: id,
        account_handle: $('handoff-account').value.trim(),
        caption: $('handoff-caption').value.trim(),
        scheduled_at: $('handoff-schedule').value,
        scheduled_timezone: 'America/Los_Angeles',
      } });
      toast(`已建发布计划 ${r.plan && r.plan.plan_no ? r.plan.plan_no : ''}`);
      await refresh();
    }
  } catch (err) { toast(err.message, 'error'); }
});

(async () => {
  try {
    await loadStatus();
    await loadList();
  } catch (err) { toast(err.message, 'error'); }
})();
