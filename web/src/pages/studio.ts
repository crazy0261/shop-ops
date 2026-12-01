import { ApiError, currentSession, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openModal: (id: string) => void
  closeModal: (id: string) => void
}

interface StoreInfo {
  id: string
  alias: string
  name: string
  country: string
}

interface ProductListItem {
  id: string
  title: string
  status: string
  status_label?: string
  category?: { id: string; path: string } | null
  completeness: number | null
  missing: string[] | null
}

interface ProductAsset {
  id: string
  file_id: string | null
  role: string
  fingerprint: string
  license_note: string
  sort_no: number
}

interface ProductDetail extends ProductListItem {
  assets: ProductAsset[]
  variants: unknown[]
}

interface SetAsset {
  id: string
  file_id: string
  role: string
  qa: Record<string, unknown>
  parent_asset_id: string | null
  region_ratio: string | null
}

interface ContentSet {
  id: string
  product_id: string
  store_id: string | null
  status: string
  qa_passed_count: number
  copyright: string
  copyright_note: string | null
  created_at: string
  assets?: SetAsset[]
}

interface Production {
  id: string
  store_id: string
  product_id: string
  stage: string
  stage_label: string
  rework_count: number
  blocked_reason: string | null
}

interface TraceEvent {
  id: string
  stage: string
  event: string
  detail: Record<string, unknown>
  created_at: string
}

const QA_ITEMS: Array<[string, string]> = [
  ['subject', '主体正确'],
  ['size_ratio', '尺寸比例'],
  ['text', '文字无错'],
  ['material', '材质可信'],
  ['compliance', '合规无违禁'],
  ['product_match', '与商品一致'],
]

const STAGE_ORDER = ['direction', 'prompt', 'qc', 'generate', 'return', 'diagnose', 'publish']
const STAGE_LABEL: Record<string, string> = {
  direction: '方向',
  prompt: '提示词',
  qc: '质检',
  generate: '生成',
  return: '回传',
  diagnose: '诊断',
  publish: '发布',
  blocked: '阻断',
}

const state = {
  store: null as StoreInfo | null,
  products: [] as ProductListItem[],
  product: null as ProductDetail | null,
  thread: null as Record<string, unknown> | null,
  selected: new Set<string>(),
  qa: null as { qa: Record<string, boolean>; reviewer: string } | null,
  set: null as ContentSet | null,
  production: null as Production | null,
}

function shell(): ShellApi {
  return (window as unknown as { Shell: ShellApi }).Shell
}

function toast(message: string, kind = 'ok', ms?: number): void {
  shell().toast(message, kind, ms)
}

function esc(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  )
}

function byId<T extends HTMLElement>(id: string): T | null {
  return document.getElementById(id) as T | null
}

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    return `${caught.body.message}${caught.body.hint ? ` · ${caught.body.hint}` : ''}`
  }
  return '请求失败，请刷新后重试'
}

function setText(id: string, text: string): void {
  const node = byId(id)
  if (node) node.textContent = text
}

function storeLabel(): string {
  return state.store ? `${state.store.alias} · ${state.store.country}` : '未选择店铺'
}

async function load(): Promise<void> {
  try {
    const session = await currentSession()
    state.store = session.store
  } catch {
    state.store = null
  }
  try {
    const data = await request<{ items: ProductListItem[] }>('/api/v1/products?page_size=50')
    state.products = data.items
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
  const select = byId<HTMLSelectElement>('studioProduct')
  if (select) {
    select.innerHTML =
      '<option value="">从商品档案选择商品</option>' +
      state.products.map((product) => `<option value="${product.id}">${esc(product.title)}</option>`).join('')
    if (state.products.length === 0) {
      select.innerHTML = '<option value="">商品档案为空，先去建商品</option>'
    }
  }
  setText('handoffStore', storeLabel())
  setText('vHandoffStore', storeLabel())
  renderSet()
  renderVideo()
}

async function pickProduct(): Promise<void> {
  const select = byId<HTMLSelectElement>('studioProduct')
  const productId = select?.value ?? ''
  if (!productId) {
    state.product = null
    state.thread = null
    state.selected.clear()
    renderFacts()
    renderAssets()
    return
  }
  try {
    state.product = await request<ProductDetail>(`/api/v1/products/${productId}`)
    state.thread = await request<Record<string, unknown>>(
      `/api/v1/content/products/${productId}/style-thread`,
    )
    state.selected.clear()
    const thread = byId('threadState')
    if (thread) thread.textContent = '风格线程已绑定'
    renderFacts()
    renderAssets()
    setText('studioStageBadge', '停在 02')
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function renderFacts(): void {
  const host = byId('studioFacts')
  if (!host) return
  if (!state.product) {
    host.innerHTML = '<span class="hint">先选商品</span>'
    return
  }
  const product = state.product
  const tags: string[] = []
  tags.push(`<span class="tag">${esc(product.title)}</span>`)
  if (product.category?.path) tags.push(`<span class="tag">${esc(product.category.path)}</span>`)
  if (product.completeness === null) tags.push('<span class="badge warn">完整度待补</span>')
  else tags.push(`<span class="badge info">完整度 ${product.completeness}%</span>`)
  for (const missing of product.missing ?? []) {
    tags.push(`<span class="badge warn">${esc(missing)} 待补</span>`)
  }
  if ((product.missing ?? []).length === 0) tags.push('<span class="badge ok">必填字段齐</span>')
  host.innerHTML = tags.join('')
}

function renderAssets(): void {
  const host = byId('studioAssets')
  if (!host) return
  const assets = state.product?.assets ?? []
  const usable = assets.filter((asset) => asset.file_id)
  if (usable.length === 0) {
    host.innerHTML = '<div class="empty" style="grid-column:1/-1">商品档案没有带文件的素材；先去商品档案挂素材</div>'
    return
  }
  host.innerHTML = usable
    .map((asset) => {
      const checked = state.selected.has(asset.id) ? 'checked' : ''
      return `<label class="card" style="margin-top:0;cursor:pointer;padding:9px 10px">
        <div class="row" style="justify-content:space-between;gap:6px">
          <span style="font-size:11.5px;font-weight:600">${esc(asset.role)}</span>
          <input type="checkbox" data-asset="${asset.id}" ${checked}>
        </div>
        <div class="dim mono" style="font-size:10.5px;margin-top:4px;word-break:break-all">${esc(asset.fingerprint.slice(0, 18))}</div>
        <div class="dim" style="font-size:10.5px;margin-top:2px">${esc(asset.license_note)}</div>
      </label>`
    })
    .join('')
  host.querySelectorAll<HTMLInputElement>('[data-asset]').forEach((checkbox) => {
    checkbox.addEventListener('change', () => {
      const id = checkbox.getAttribute('data-asset')
      if (!id) return
      if (checkbox.checked) state.selected.add(id)
      else state.selected.delete(id)
    })
  })
}

function selectedAssets(): ProductAsset[] {
  const assets = state.product?.assets ?? []
  return assets.filter((asset) => asset.file_id && state.selected.has(asset.id))
}

function openBuildSet(): void {
  if (!state.product) {
    toast('先选商品', 'warn')
    return
  }
  const assets = selectedAssets()
  if (assets.length < 2) {
    toast('至少 2 张通过 QA 的成品才能建组，当前只选了 ' + assets.length + ' 张', 'danger')
    return
  }
  state.qa = null
  document.querySelectorAll<HTMLInputElement>('[data-qa]').forEach((checkbox) => {
    checkbox.checked = false
  })
  const reviewer = byId<HTMLInputElement>('qaReviewer')
  if (reviewer) reviewer.value = ''
  setText('qaAsset', String(assets.length))
  shell().openModal('m-qa')
}

function submitQA(): void {
  const reviewer = byId<HTMLInputElement>('qaReviewer')?.value.trim() ?? ''
  const qa: Record<string, boolean> = {}
  let all = true
  for (const [key] of QA_ITEMS) {
    const checkbox = document.querySelector<HTMLInputElement>(`[data-qa="${key}"]`)
    const checked = checkbox?.checked === true
    qa[key] = checked
    if (!checked) all = false
  }
  if (!all) {
    toast('已记为未通过：六项未全过，补齐后重新提交；缺一项不能进组', 'warn', 4200)
    return
  }
  if (!reviewer) {
    toast('复核人必填：AI 不能自己签名', 'danger')
    return
  }
  state.qa = { qa, reviewer }
  shell().closeModal('m-qa')
  shell().openModal('m-editgroup')
  const auth = byId<HTMLSelectElement>('gbAuth')
  if (auth) auth.value = ''
  const note = byId<HTMLTextAreaElement>('gbNote')
  if (note) note.value = ''
  const hint = byId('gbNoteHint')
  if (hint) hint.style.display = 'block'
}

async function saveGroup(): Promise<void> {
  if (!state.product) {
    toast('先选商品', 'warn')
    return
  }
  if (!state.qa) {
    toast('先完成六项 QA', 'danger')
    return
  }
  const auth = byId<HTMLSelectElement>('gbAuth')?.value ?? ''
  const note = byId<HTMLTextAreaElement>('gbNote')?.value.trim() ?? ''
  if (!auth) {
    toast('先确认版权口径（自有 / 已授权）', 'danger')
    return
  }
  if (!note) {
    toast('选「自有 / 已授权」必须写备注', 'danger')
    return
  }
  const assets = selectedAssets()
  if (assets.length < 2) {
    toast('至少 2 张过 QA 的成品才能建组', 'danger')
    return
  }
  try {
    state.set = await request<ContentSet>('/api/v1/content/sets', {
      method: 'POST',
      body: JSON.stringify({
        product_id: state.product.id,
        store_id: state.store?.id ?? null,
        copyright: auth,
        copyright_note: note,
        style_thread: state.thread,
        assets: assets.map((asset) => ({
          file_id: asset.file_id,
          role: asset.role,
          qa: state.qa?.qa,
          reviewer: state.qa?.reviewer,
        })),
      }),
    })
    shell().closeModal('m-editgroup')
    toast(`图组已建：${assets.length} 张过 QA · 版权已确认`, 'ok', 4200)
    renderSet()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

function renderSet(): void {
  const set = state.set
  const summary = byId('setSummary')
  const badge = byId('setBadge')
  const host = byId('studioSetAssets')
  const gen = byId<HTMLButtonElement>('genBtn')
  const genHint = byId('genHint')
  if (!host) return
  if (!set) {
    if (summary) summary.textContent = '未建图组'
    if (badge) {
      badge.className = 'badge'
      badge.textContent = '—'
    }
    if (gen) gen.disabled = true
    if (genHint) genHint.textContent = '先选商品并建图组，才能提交生成。'
    host.innerHTML = '<div class="empty" style="grid-column:1/-1">还没有图组</div>'
    return
  }
  const assets = set.assets ?? []
  if (summary) summary.textContent = `${assets.length} 张 · 过 QA ${set.qa_passed_count} 张 · ${set.copyright === 'own' ? '自有' : '已授权'}`
  if (badge) {
    badge.className = `badge ${set.status === 'handoff' ? 'info' : 'ok'}`
    badge.textContent = set.status === 'handoff' ? '已交接' : '可交接'
  }
  host.innerHTML = assets
    .map((asset) => {
      const qa = asset.qa ?? {}
      const passed = typeof qa.reviewer === 'string' && qa.reviewer.trim() !== '' && QA_ITEMS.every(([key]) => qa[key] === true)
      return `<div class="card" style="margin-top:0;padding:9px 10px">
        <div class="row" style="justify-content:space-between"><span style="font-size:11.5px;font-weight:600">${esc(asset.role)}</span><span class="badge ${passed ? 'ok' : 'warn'}">${passed ? 'QA 通过' : 'QA 未过'}</span></div>
        <div class="dim mono" style="font-size:10px;margin-top:4px;word-break:break-all">${esc(asset.file_id.slice(0, 12))}</div>
      </div>`
    })
    .join('')
  if (gen) gen.disabled = set.status === 'handoff' || assets.length === 0
  if (genHint) {
    genHint.textContent =
      set.status === 'handoff'
        ? '已交接；改图 / 换图需重新建组。'
        : '生成只登记请求：未配模型密钥时只出占位，占位不能 QA、不能进组。'
  }
}

async function generateSet(): Promise<void> {
  if (!state.set) {
    toast('先建图组', 'warn')
    return
  }
  const assets = selectedAssets()
  const base = assets[0]?.fingerprint ?? state.product?.assets?.[0]?.fingerprint
  if (!base) {
    toast('没有可用底图：先给商品挂素材', 'warn')
    return
  }
  if (!state.thread) {
    toast('风格线程未绑定：重新选一次商品', 'warn')
    return
  }
  const prompt = byId<HTMLTextAreaElement>('genReq')?.value.trim() ?? ''
  if (!prompt) {
    toast('生成要求不能空：至少写清楚语言、卖点和禁区', 'danger')
    return
  }
  try {
    const result = await request<{
      results?: Array<{ placeholder?: boolean; reason?: string }>
      assets?: SetAsset[]
      qa_passed_count?: number
      status?: string
    }>(`/api/v1/content/sets/${state.set.id}/assets`, {
      method: 'POST',
      body: JSON.stringify({
        actions: [
          {
            kind: 'generate',
            base_fingerprint: base,
            style_thread: state.thread,
            prompt,
            ratio: '1:1',
          },
        ],
      }),
    })
    const outcome = result.results?.[0]
    if (outcome?.placeholder) {
      toast(`已登记生成请求：${outcome.reason ?? '只出占位'}`, 'warn', 5200)
    } else {
      toast('生成任务已登记', 'ok')
    }
    state.set = {
      ...state.set,
      status: result.status ?? state.set.status,
      qa_passed_count: result.qa_passed_count ?? state.set.qa_passed_count,
      assets: result.assets ?? state.set.assets,
    }
    renderSet()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

function openHandoff(): void {
  if (!state.set) {
    toast('先建图组', 'warn')
    return
  }
  if (!state.store) {
    toast('先在配置管理选择店铺，再交接', 'warn', 4200)
    return
  }
  setText('handoffStore', storeLabel())
  const acc = byId<HTMLInputElement>('handoffAcc')
  if (acc) acc.value = ''
  shell().openModal('m-handoff')
}

async function createPlan(): Promise<void> {
  if (!state.set) return
  const account = byId<HTMLInputElement>('handoffAcc')?.value.trim() ?? ''
  if (!account) {
    toast('发布账号必填', 'danger')
    return
  }
  try {
    const result = await request<{
      already_handed_off: boolean
      plan_no: string
      channel: string
    }>(`/api/v1/content/sets/${state.set.id}/handoff`, {
      method: 'POST',
      body: JSON.stringify({ store_id: state.store?.id ?? null, account_id: account }),
    })
    shell().closeModal('m-handoff')
    const badge = byId('setBadge')
    if (badge) {
      badge.className = 'badge info'
      badge.textContent = `已交接 · ${result.plan_no}`
    }
    const hint = byId('handoffHint')
    if (hint) hint.textContent = `计划 ${result.plan_no} 已生成 · 待预检 · 通道 ${result.channel}`
    toast(
      result.already_handed_off
        ? `这个图组已经交接过了：${result.plan_no}`
        : `已生成图文计划 ${result.plan_no}：待预检。到发布工作台完成 12 项预检与确认。`,
      result.already_handed_off ? 'warn' : 'ok',
      5200,
    )
    if (state.set) state.set.status = 'handoff'
    renderSet()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

// --------------------------------------------------------------------------
// 视频八段
// --------------------------------------------------------------------------
function renderStages(): void {
  const host = byId('videoStages')
  if (!host || !state.production) {
    if (host) host.innerHTML = ''
    return
  }
  const production = state.production
  host.innerHTML = STAGE_ORDER.map((stage, index) => {
    const active = production.stage === stage
    const blocked = production.stage === 'blocked' && stage === 'diagnose'
    return `<span class="chip ${active ? 'active' : ''}" style="cursor:default">${String(index + 1).padStart(2, '0')} ${STAGE_LABEL[stage]}${blocked ? '（阻断）' : ''}</span>`
  }).join('')
}

function renderVideo(): void {
  renderStages()
  const summary = byId('videoSummary')
  const panel = byId('videoPanel')
  if (!panel) return
  if (!state.production) {
    if (summary) summary.textContent = '未建生产单'
    panel.innerHTML = '<div class="empty">先建生产单：方向 → 提示词 → 质检 → 生成 → 回传 → 诊断 → 发布</div>'
    return
  }
  const production = state.production
  if (summary) summary.textContent = `${production.stage_label} · 返工 ${production.rework_count}/2`
  const stage = production.stage
  if (stage === 'blocked') {
    panel.innerHTML = `<div class="notice danger" style="margin:0"><span class="n-title">阻断</span>${esc(production.blocked_reason ?? '两次返工仍不过')}。阻断是终态，不能清零重试；需人工新建单重做。</div>`
    return
  }
  if (stage === 'direction') {
    panel.innerHTML = `
      <div class="label" style="margin-bottom:6px">方向（三选一，各带钩子与理由）</div>
      <div class="grid g3" style="gap:8px">
        ${[
          ['d1', '痛点开场', '先展示乱，再展示收纳后'],
          ['d2', '结果先行', '先给整理后的效果，再回放过程'],
          ['d3', '对比测评', '55L vs 30L 同场景对比'],
        ]
          .map(
            ([id, hook, reason]) =>
              `<label class="card" style="margin-top:0;padding:9px 10px;cursor:pointer"><div class="row" style="justify-content:space-between"><b style="font-size:12px">${hook}</b><input type="radio" name="vidDir" value="${id}"></div><div class="dim" style="font-size:10.5px;margin-top:4px">${reason}</div></label>`,
          )
          .join('')}
      </div>
      <div class="row" style="margin-top:10px"><button class="btn primary sm" onclick="submitDirection()">选定方向</button><span class="hint">未选不能进下一段</span></div>`
    return
  }
  if (stage === 'prompt') {
    panel.innerHTML = `
      <div class="field"><label class="label">提示词（版本可回看，每次变更写原因）</label><textarea class="textarea" id="vidPrompt" style="min-height:64px" placeholder="写清镜头、时长、卖点；只写档案事实"></textarea></div>
      <div class="field"><label class="label">变更原因</label><input class="input" id="vidReason" placeholder="例如：首版，突出折叠厚度"></div>
      <div class="row"><button class="btn primary sm" onclick="submitPrompt()">保存提示词</button><span class="hint">提示词过校验才可用</span></div>`
    return
  }
  if (stage === 'qc') {
    panel.innerHTML = `
      <div class="label" style="margin-bottom:6px">must-fix 必须清零</div>
      <div class="grid g3" style="gap:8px">
        <label class="check"><input type="checkbox" data-mustfix="字幕错字"> 字幕错字</label>
        <label class="check"><input type="checkbox" data-mustfix="节奏拖沓"> 节奏拖沓</label>
        <label class="check"><input type="checkbox" data-mustfix="比例不符"> 比例不符</label>
      </div>
      <div class="field" style="margin-top:10px"><label class="label">确认人<span class="req">*</span></label><input class="input" id="vidConfirmer" placeholder="填真实姓名"></div>
      <div class="row"><button class="btn primary sm" onclick="submitQc()">质检通过，进生成</button><span class="hint">must-fix 未清零不能进生成</span></div>`
    return
  }
  if (stage === 'generate') {
    panel.innerHTML = `
      <div class="grid g2" style="gap:10px">
        <div class="field"><label class="label">外部工具链接</label><input class="input" id="vidLink" placeholder="外部工具生成页 / 项目链接"></div>
        <div class="field"><label class="label">消耗点数</label><input class="input mono" id="vidPoints" value="0"></div>
      </div>
      <div class="row"><button class="btn primary sm" onclick="submitGenerate()">提交生成</button><span class="hint">外部工具执行，只记项目链接与点数</span></div>`
    return
  }
  if (stage === 'return') {
    panel.innerHTML = `
      <div class="grid g2" style="gap:10px">
        <div class="field"><label class="label">时长（秒）</label><input class="input mono" id="vidDuration" value="30"></div>
        <div class="field"><label class="label">比例</label><select class="select" id="vidRatio"><option>9:16</option><option>1:1</option><option>16:9</option></select></div>
        <div class="field"><label class="label">宽</label><input class="input mono" id="vidWidth" value="1080"></div>
        <div class="field"><label class="label">高</label><input class="input mono" id="vidHeight" value="1920"></div>
      </div>
      <div class="field"><label class="label">水印核验</label><select class="select" id="vidWatermark"><option value="none">无</option><option value="has">有</option><option value="unverified">未核验</option></select></div>
      <div class="row"><button class="btn primary sm" onclick="submitReturn()">回传并校验</button><span class="hint">时长 ±2 秒；短边 ≥540 且长边 ≥960；水印未核验不放行</span></div>`
    return
  }
  if (stage === 'diagnose') {
    panel.innerHTML = `
      <div class="field"><label class="label">诊断备注</label><textarea class="textarea" id="vidNote" style="min-height:54px" placeholder="人判定：为什么能发 / 为什么退回"></textarea></div>
      <div class="row"><button class="btn primary sm" onclick="submitDiagnose(true)">诊断通过，进发布</button><button class="btn sm ghost" onclick="submitDiagnose(false)">诊断不通过，返工</button><span class="hint">两次返工仍不过 → 阻断</span></div>`
    return
  }
  panel.innerHTML = `
    <div class="notice info" style="margin:0"><span class="n-title">可交接</span>诊断已通过；交接时带店铺与账号，只生成计划草稿。</div>
    <div class="row" style="margin-top:10px"><button class="btn primary sm" onclick="openVideoHandoff()">交接视频到发布工作台</button></div>`
}

async function refreshTrace(): Promise<void> {
  const host = byId('videoTrace')
  if (!host || !state.production) return
  try {
    const trace = await request<Production & { events: TraceEvent[] }>(
      `/api/v1/content/productions/${state.production.id}/trace`,
    )
    host.innerHTML =
      trace.events.length === 0
        ? '<div class="hint">暂无事件</div>'
        : trace.events
            .map(
              (event) =>
                `<div class="row" style="justify-content:space-between;border-bottom:1px solid var(--line-soft);padding:5px 0;font-size:11.5px"><span><span class="mono dim">${event.stage}</span> · ${esc(event.event.replace('content.production.', ''))}</span><span class="mono dim">${esc(event.created_at.slice(5, 19).replace('T', ' '))}</span></div>`,
            )
            .join('')
  } catch {
    host.innerHTML = '<div class="hint">轨迹加载失败</div>'
  }
}

async function createProduction(): Promise<void> {
  if (!state.product) {
    toast('先选商品', 'warn')
    return
  }
  if (!state.store) {
    toast('先在配置管理选择店铺，再建视频生产单', 'warn', 4200)
    return
  }
  try {
    state.production = await request<Production>('/api/v1/content/productions', {
      method: 'POST',
      body: JSON.stringify({
        store_id: state.store.id,
        product_id: state.product.id,
        duration_sec: '30',
        ratio: '9:16',
      }),
    })
    toast('已建视频生产单：停在方向', 'ok')
    renderVideo()
    void refreshTrace()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

async function advance(action: string, body: Record<string, unknown>): Promise<void> {
  if (!state.production) return
  try {
    const result = await request<Production & { accepted?: boolean; problems?: string[] }>(
      `/api/v1/content/productions/${state.production.id}/${action}`,
      { method: 'POST', body: JSON.stringify(body) },
    )
    state.production = result
    renderVideo()
    void refreshTrace()
    if (result.accepted === false) {
      toast(`回传未通过：${(result.problems ?? []).join('；')}`, 'danger', 6000)
    }
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

async function submitDirection(): Promise<void> {
  const picked = document.querySelector<HTMLInputElement>('input[name="vidDir"]:checked')
  if (!picked) {
    toast('三个方向必须选一个', 'danger')
    return
  }
  await advance('direction', { direction: { id: picked.value } })
}

async function submitPrompt(): Promise<void> {
  const text = byId<HTMLTextAreaElement>('vidPrompt')?.value.trim() ?? ''
  const reason = byId<HTMLInputElement>('vidReason')?.value.trim() ?? ''
  if (!text) {
    toast('提示词不能为空', 'danger')
    return
  }
  await advance('prompt', { text, reason })
}

async function submitQc(): Promise<void> {
  const mustFix = Array.from(document.querySelectorAll<HTMLInputElement>('[data-mustfix]'))
    .filter((checkbox) => checkbox.checked)
    .map((checkbox) => checkbox.getAttribute('data-mustfix') ?? '')
  const confirmed = byId<HTMLInputElement>('vidConfirmer')?.value.trim() ?? ''
  await advance('qc', { must_fix: mustFix, confirmed_by: confirmed })
}

async function submitGenerate(): Promise<void> {
  const external_link = byId<HTMLInputElement>('vidLink')?.value.trim() ?? null
  const points = Number(byId<HTMLInputElement>('vidPoints')?.value ?? 0)
  await advance('generate', { external_link, points: Number.isFinite(points) ? points : 0 })
}

async function submitReturn(): Promise<void> {
  const duration_sec = byId<HTMLInputElement>('vidDuration')?.value ?? '30'
  const ratio = byId<HTMLSelectElement>('vidRatio')?.value ?? '9:16'
  const width = Number(byId<HTMLInputElement>('vidWidth')?.value ?? 1080)
  const height = Number(byId<HTMLInputElement>('vidHeight')?.value ?? 1920)
  const watermark = byId<HTMLSelectElement>('vidWatermark')?.value ?? 'none'
  await advance('return', { duration_sec, width, height, ratio, watermark })
}

async function submitDiagnose(passed: boolean): Promise<void> {
  const note = byId<HTMLTextAreaElement>('vidNote')?.value.trim() ?? ''
  await advance('diagnose', { passed, note })
}

function openVideoHandoff(): void {
  if (!state.production) {
    toast('先建生产单', 'warn')
    return
  }
  if (state.production.stage !== 'publish') {
    toast('诊断通过后才能交接', 'warn')
    return
  }
  if (!state.store) {
    toast('先在配置管理选择店铺', 'warn')
    return
  }
  setText('vHandoffStore', storeLabel())
  const acc = byId<HTMLInputElement>('vHandoffAcc')
  if (acc) acc.value = ''
  shell().openModal('m-vhandoff')
}

async function createVideoPlan(): Promise<void> {
  if (!state.production || !state.store) return
  const account = byId<HTMLInputElement>('vHandoffAcc')?.value.trim() ?? ''
  if (!account) {
    toast('发布账号必填', 'danger')
    return
  }
  try {
    const result = await request<{ already_handed_off: boolean; plan_no: string }>(
      `/api/v1/content/productions/${state.production.id}/handoff`,
      {
        method: 'POST',
        body: JSON.stringify({ store_id: state.store.id, account_id: account }),
      },
    )
    shell().closeModal('m-vhandoff')
    toast(
      result.already_handed_off
        ? `这个生产单已经交接过了：${result.plan_no}`
        : `已生成视频计划 ${result.plan_no}：待预检`,
      result.already_handed_off ? 'warn' : 'ok',
      5200,
    )
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

// --------------------------------------------------------------------------
// 静态交互
// --------------------------------------------------------------------------
function pickTool(element: HTMLElement): void {
  const name = element.getAttribute('data-tool') ?? '商品套图'
  const ratio = element.getAttribute('data-ratio') ?? '1:1'
  setText('curTool', name)
  toast(`已切到「${name}」· ${ratio}`, 'ok')
}

function stepTip(step: number): void {
  if (step === 1) toast('01 选商品：从上方下拉框选一个商品档案', 'info')
  else if (step === 2) toast('02 选底图：勾选 ≥2 张商品素材，底图一生一次', 'info')
  else if (step === 3) toast('03 生成设置：比例 1:1；风格线程与档案绑定', 'info')
  else if (step === 4) toast('04 卖点与要求：只写档案事实，缺就报缺', 'info')
  else toast('05 包含模块：建组后即可生成；未配密钥只出占位', 'info')
}

function checkDK(): void {
  toast('DesignKit 未登录：在终端执行登录命令后刷新；工作台不保存访问密钥。', 'warn', 4600)
}

function batchGen(): void {
  toast('批量生成需要先选商品与底图；本版按单商品推进，不伪造批量产物', 'warn', 4200)
}

function boot(): void {
  document.querySelectorAll<HTMLElement>('[data-sec]').forEach((item) => {
    item.addEventListener('click', () => {
      document.querySelectorAll<HTMLElement>('[data-sec]').forEach((node) => {
        node.classList.toggle('active', node === item)
      })
      const section = item.getAttribute('data-sec')
      if (section === 'video') {
        byId('videoCard')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      } else if (section !== 'home' && section !== 'suite') {
        toast('该分区本版未展开；图组与视频在主画布', 'warn')
      }
    })
  })
  void load()
}

const globals = window as unknown as Record<string, unknown>
globals.pickProduct = pickProduct
globals.openBuildSet = openBuildSet
globals.submitQA = submitQA
globals.saveGroup = saveGroup
globals.generateSet = generateSet
globals.openHandoff = openHandoff
globals.createPlan = createPlan
globals.createProduction = createProduction
globals.submitDirection = submitDirection
globals.submitPrompt = submitPrompt
globals.submitQc = submitQc
globals.submitGenerate = submitGenerate
globals.submitReturn = submitReturn
globals.submitDiagnose = submitDiagnose
globals.openVideoHandoff = openVideoHandoff
globals.createVideoPlan = createVideoPlan
globals.pickTool = pickTool
globals.stepTip = stepTip
globals.checkDK = checkDK
globals.batchGen = batchGen

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
