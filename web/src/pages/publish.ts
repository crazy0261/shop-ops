import { ApiError, currentSession, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openModal: (id: string) => void
  closeModal: (id: string) => void
  openDrawer: (id: string) => void
  closeDrawer: (id: string) => void
}

interface StoreInfo {
  id: string
  alias: string
  name: string
  country: string
}

interface Account {
  id: string
  platform_handle: string
  display_name: string | null
  auth_status: string
  quota_text: string | null
}

interface Plan {
  id: string
  plan_no: string
  store_id: string
  account_id: string
  content_type: 'video' | 'image'
  source_kind: string
  local_status: string
  remote_status: string
  version: number
  channel: 'real' | 'sandbox' | 'browser'
  scheduled_at: string | null
  timezone: string | null
  payload: Record<string, unknown>
  precheck_passed: boolean | null
  quota: { source: string; note: string }
}

interface PrecheckItem {
  id: string
  label: string
  level: 'block' | 'confirm'
  passed: boolean
  detail: string
  fix: string
}

interface PlanDetail extends Plan {
  authorization: { version: number; authorized_by: string; authorized_at: string } | null
  receipt: { platform_post_id: string; raw_text: string; simulated: boolean; created_at: string; note: string } | null
  handoff: { instruction: string; filled_post_url: string | null; filled_at: string | null } | null
  remote: { remote_status: string; raw: Record<string, unknown>; fetched_at: string } | null
  platform_precheck: { passed: boolean; raw_text: string; valid_until: string; version: number; created_at: string } | null
  precheck: { version: number; passed: boolean; items: PrecheckItem[]; created_at: string } | null
}

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  prechecked: '已预检',
  ready: '待发',
  authorized: '已授权',
  publishing: '发布中',
  published: '已发布',
  to_verify: '待核对',
  missed: '漏发',
  failed: '失败',
  archived: '已归档',
}
const STATUS_CLS: Record<string, string> = {
  draft: 'muted',
  prechecked: 'warn',
  ready: 'warn',
  authorized: 'info',
  publishing: 'info',
  published: 'ok',
  to_verify: 'warn',
  missed: 'danger',
  failed: 'danger',
  archived: 'muted',
}
const REMOTE_LABEL: Record<string, string> = {
  not_submitted: '未提交',
  processing: '处理中',
  success: '成功',
  failed: '失败',
  to_verify: '待核对',
}
const TYPE_LABEL: Record<string, string> = { video: '视频', image: '图文' }
const CHANNEL_LABEL: Record<string, string> = { real: '真实发布', sandbox: '沙箱', browser: '浏览器交接' }

const state = {
  store: null as StoreInfo | null,
  accounts: [] as Account[],
  plans: [] as Plan[],
  current: null as PlanDetail | null,
  ack: false,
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

function setText(id: string, text: string): void {
  const node = byId(id)
  if (node) node.textContent = text
}

function errorText(caught: unknown): string {
  if (caught instanceof ApiError) {
    return `${caught.body.message}${caught.body.hint ? ` · ${caught.body.hint}` : ''}`
  }
  return '请求失败，请刷新后重试'
}

function accountLabel(accountId: string): string {
  const account = state.accounts.find((item) => item.id === accountId)
  if (!account) return accountId.slice(0, 8)
  return account.platform_handle + (account.auth_status === 'authorized' ? '' : '（过期）')
}

function timeText(iso: string | null): string {
  if (!iso) return '未排期'
  return iso.slice(5, 16).replace('T', ' ')
}

function statusBadge(status: string): string {
  return `<span class="badge ${STATUS_CLS[status] ?? 'muted'}">${STATUS_LABEL[status] ?? status}</span>`
}

async function loadSession(): Promise<void> {
  try {
    const session = await currentSession()
    state.store = session.store
  } catch {
    state.store = null
  }
  setText('pubStore', state.store ? `${state.store.alias} · ${state.store.country}` : '未选择店铺')
  const npStore = byId<HTMLInputElement>('npStore')
  if (npStore) npStore.value = state.store ? `${state.store.alias} · ${state.store.country}` : '未选择店铺'
  if (!state.store) {
    toast('先选店铺：发布计划必须归属一个店铺', 'warn', 4200)
    return
  }
  try {
    const accounts = await request<{ items: Account[] }>(
      `/api/v1/publish/accounts?store_id=${state.store.id}`,
    )
    state.accounts = accounts.items
  } catch {
    state.accounts = []
  }
  const authorized = state.accounts.filter((item) => item.auth_status === 'authorized').length
  const expired = state.accounts.length - authorized
  const pool = byId('accountPool')
  if (pool) {
    pool.innerHTML =
      state.accounts.length === 0
        ? '<span class="badge muted">待补：未配置发布账号</span>'
        : `<span class="badge ok"><span class="dot"></span>${authorized} 个可用</span> <span class="badge ${expired > 0 ? 'danger' : 'muted'}"><span class="dot"></span>${expired} 个授权过期</span>`
  }
  const filter = byId<HTMLSelectElement>('filterAccount')
  if (filter) {
    filter.innerHTML =
      '<option value="">全部发布账号</option>' +
      state.accounts.map((item) => `<option value="${item.id}">${esc(item.platform_handle)}</option>`).join('')
  }
  const accountSelect = byId<HTMLSelectElement>('npAccount')
  if (accountSelect) {
    const usable = state.accounts.filter((item) => item.auth_status === 'authorized')
    accountSelect.innerHTML =
      usable.length === 0
        ? '<option value="">待补：先到配置管理建发布账号</option>'
        : usable.map((item) => `<option value="${item.id}">${esc(item.platform_handle)}（已授权）</option>`).join('')
  }
  await reloadPlans()
}

async function reloadPlans(): Promise<void> {
  if (!state.store) return
  try {
    const data = await request<{ items: Plan[] }>(
      `/api/v1/publish/plans?store_id=${state.store.id}`,
    )
    state.plans = data.items
    renderStats()
    renderCalendar()
    renderTable()
    renderQuota()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function renderStats(): void {
  const plans = state.plans
  const videos = plans.filter((plan) => plan.content_type === 'video').length
  const images = plans.filter((plan) => plan.content_type === 'image').length
  const published = plans.filter((plan) => plan.local_status === 'published').length
  const toVerify = plans.filter((plan) => plan.local_status === 'to_verify').length
  const missed = plans.filter((plan) => plan.local_status === 'missed').length
  const total = byId('statTotal')
  if (total) total.innerHTML = `${plans.length}<small>条</small>`
  setText('statTotalSub', `视频 ${videos} · 图文 ${images}`)
  const pub = byId('statPublished')
  if (pub) pub.innerHTML = `${published}<small>条</small>`
  const verify = byId('statVerify')
  if (verify) verify.innerHTML = `${toVerify}<small>条</small>`
  const miss = byId('statMissed')
  if (miss) miss.innerHTML = `${missed}<small>条</small>`
}

function renderCalendar(): void {
  const host = byId('calGrid')
  if (!host) return
  const startInput = byId<HTMLInputElement>('calStart')
  const start = startInput?.value ? new Date(`${startInput.value}T00:00:00`) : new Date()
  if (startInput && !startInput.value) {
    const local = new Date(start.getTime() - start.getTimezoneOffset() * 60000)
    startInput.value = local.toISOString().slice(0, 10)
  }
  const weekdays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
  const days: string[] = []
  for (let offset = 0; offset < 7; offset += 1) {
    const day = new Date(start)
    day.setDate(start.getDate() + offset)
    const key = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`
    const entries = state.plans.filter((plan) => plan.scheduled_at?.slice(0, 10) === key)
    const body =
      entries.length === 0
        ? ''
        : entries
            .map(
              (plan) =>
                `<div style="margin-top:5px;font-size:11px;color:var(--ink-2)"><span class="badge ${plan.content_type === 'video' ? 'info' : 'pink'}">${TYPE_LABEL[plan.content_type]} ${timeText(plan.scheduled_at).slice(6)}</span><br>${esc(accountLabel(plan.account_id))} · ${esc(plan.plan_no)} ${STATUS_LABEL[plan.local_status] ?? plan.local_status}</div>`,
            )
            .join('')
    days.push(
      `<div style="border:1px solid var(--line-soft);border-radius:8px;padding:8px 9px;min-height:104px"><div class="mono" style="font-size:10.5px;color:var(--ink-3)">${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')} ${weekdays[day.getDay()]}</div>${body || '<div style="margin-top:8px;color:var(--ink-3);font-size:11px">空</div>'}</div>`,
    )
  }
  host.innerHTML = days.join('')
}

function filteredPlans(): Plan[] {
  const type = byId<HTMLSelectElement>('filterType')?.value ?? ''
  const status = byId<HTMLSelectElement>('filterStatus')?.value ?? ''
  const account = byId<HTMLSelectElement>('filterAccount')?.value ?? ''
  return state.plans.filter(
    (plan) =>
      (!type || plan.content_type === type) &&
      (!status || plan.local_status === status) &&
      (!account || plan.account_id === account),
  )
}

function renderTable(): void {
  const rows = byId('planRows')
  if (!rows) return
  const plans = filteredPlans()
  setText('planSummary', `共 ${plans.length} 条`)
  if (plans.length === 0) {
    rows.innerHTML = '<tr><td colspan="10" class="tbl-empty">还没有发布计划</td></tr>'
    return
  }
  rows.innerHTML = plans
    .map((plan) => {
      return `<tr class="${plan.local_status === 'missed' ? 'hl-danger' : ''}" data-plan="${plan.id}">
        <td class="mono">${plan.local_status === 'missed' ? '<span class="badge danger">漏发</span> ' : ''}${esc(plan.plan_no)}</td>
        <td>${TYPE_LABEL[plan.content_type]}</td>
        <td>${esc(state.store?.alias ?? '')}</td>
        <td>${esc(accountLabel(plan.account_id))}</td>
        <td class="mono">${timeText(plan.scheduled_at)}</td>
        <td>${statusBadge(plan.local_status)}</td>
        <td><span class="badge muted">${REMOTE_LABEL[plan.remote_status] ?? plan.remote_status}</span></td>
        <td>${plan.precheck_passed === null ? '<span class="tbd">未跑</span>' : plan.precheck_passed ? '<span class="badge ok">通过</span>' : '<span class="badge danger">拦住</span>'}</td>
        <td class="dim">${plan.local_status === 'missed' ? '无（漏发）' : plan.local_status === 'published' || plan.local_status === 'to_verify' ? '待回读' : '—'}</td>
        <td><button class="linkbtn" data-action="detail" data-plan="${plan.id}">详情</button>${plan.local_status === 'missed' ? ` · <button class="linkbtn" data-action="replan" data-plan="${plan.id}">重排</button>` : ''}${plan.local_status === 'to_verify' ? ` · <button class="linkbtn" data-action="backfill" data-plan="${plan.id}">回填</button>` : ''}</td>
      </tr>`
    })
    .join('')
}

function renderQuota(): void {
  const rows = byId('quotaRows')
  if (!rows) return
  if (state.accounts.length === 0) {
    rows.innerHTML = '<tr><td colspan="7" class="tbl-empty">还没有可用发布账号</td></tr>'
    return
  }
  rows.innerHTML = state.accounts
    .map(
      (account) => `<tr>
        <td>TikTok</td><td>${esc(account.platform_handle)}</td>
        <td class="num">—</td><td class="num">—</td><td class="num">—</td><td class="num">—</td>
        <td><span class="tbd" title="${account.auth_status === 'authorized' ? '平台未返回配额' : '授权过期，平台不返回配额'}">待补</span></td>
      </tr>`,
    )
    .join('')
}

async function openDetail(planId: string): Promise<void> {
  try {
    state.current = await request<PlanDetail>(`/api/v1/publish/plans/${planId}`)
    renderDrawer()
    shell().openDrawer('dPlan')
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function renderDrawer(): void {
  const plan = state.current
  if (!plan) return
  setText('planId', plan.plan_no)
  const badge = byId('planState')
  if (badge) {
    badge.className = `badge ${STATUS_CLS[plan.local_status] ?? 'muted'}`
    badge.textContent = STATUS_LABEL[plan.local_status] ?? plan.local_status
  }
  setText('planRemote', `远端 ${REMOTE_LABEL[plan.remote_status] ?? plan.remote_status}`)
  const miss = byId('missBlock')
  if (miss) miss.style.display = plan.local_status === 'missed' ? 'block' : 'none'

  setText('ownStore', state.store ? `${state.store.alias} · ${state.store.country}` : '—')
  setText('ownAccount', accountLabel(plan.account_id))
  setText('ownSchedule', `${timeText(plan.scheduled_at)} · ${plan.timezone ?? '时区待补'}`)
  setText(
    'ownAuth',
    plan.authorization
      ? `授权于 ${timeText(plan.authorization.authorized_at)} · 版本 v${plan.authorization.version}（${plan.authorization.authorized_by}）`
      : '未授权',
  )

  const items = plan.precheck?.items ?? []
  const notice = byId('precheckNotice')
  if (notice) {
    notice.className = `notice ${plan.precheck ? (plan.precheck.passed ? 'ok' : 'danger') : 'info'}`
    notice.style.marginBottom = '8px'
    notice.textContent = plan.precheck
      ? plan.precheck.passed
        ? `${items.length} 项通过（待确认项单独标注，不算阻断）`
        : '发布前检查未通过：按修法逐项处理，不要跳过阻断'
      : '还没有跑预检'
  }
  const rows = byId('precheckRows')
  if (rows) {
    rows.innerHTML =
      items.length === 0
        ? '<tr><td colspan="5" class="tbl-empty">还没有跑预检</td></tr>'
        : items
            .map(
              (item, index) => `<tr><td class="mono">${index + 1}</td><td>${esc(item.label)}</td><td><span class="badge ${item.passed ? 'ok' : item.level === 'confirm' ? 'warn' : 'danger'}">${item.passed ? '通过' : item.level === 'confirm' ? '提醒' : '拦住'}</span></td><td>${esc(item.detail)}</td><td class="dim">${esc(item.fix || '—')}</td></tr>`,
            )
            .join('')
  }
  const platform = byId('platformNotice')
  if (platform) {
    if (plan.content_type === 'image') {
      platform.innerHTML = '<b>平台预检：图文无平台预检</b>，仅本地 12 项 + 人工核对。'
    } else if (plan.platform_precheck) {
      platform.innerHTML = `<b>平台预检：${plan.platform_precheck.passed ? '通过' : '不通过'}</b> · 有效期至 ${timeText(plan.platform_precheck.valid_until)}<br><span class="mono">${esc(plan.platform_precheck.raw_text)}</span>`
    } else {
      platform.innerHTML = '<b>平台预检：未跑</b> · 视频必须通过平台预检才能确认发布。'
    }
  }
  const platformBtn = byId<HTMLButtonElement>('btnPlatform')
  if (platformBtn) {
    platformBtn.disabled = plan.content_type === 'image'
    platformBtn.title = plan.content_type === 'image' ? '图文无平台预检' : ''
  }

  setText('evChannel', CHANNEL_LABEL[plan.channel] ?? plan.channel)
  setText('evSim', plan.receipt ? String(plan.receipt.simulated) : plan.channel === 'real' ? 'false' : '—')
  setText('evPost', plan.receipt?.platform_post_id ?? '—')
  setText('evRemote', REMOTE_LABEL[plan.remote_status] ?? plan.remote_status)
  setText('evTime', plan.receipt ? timeText(plan.receipt.created_at) : '—')
  setText('evHandoff', plan.handoff?.filled_post_url ?? plan.handoff?.instruction ?? '—')

  const confirm = byId<HTMLButtonElement>('btnConfirm')
  if (confirm) {
    confirm.disabled = plan.local_status !== 'ready'
    confirm.title = plan.local_status === 'ready' ? '' : '只有待发状态才能确认发布'
  }
}

async function runPrecheck(): Promise<void> {
  if (!state.current) return
  try {
    const result = await request<{ passed: boolean; warnings: number; items: PrecheckItem[] }>(
      `/api/v1/publish/plans/${state.current.id}/precheck`,
      { method: 'POST' },
    )
    toast(
      result.passed
        ? `12 项预检已跑：通过，提醒 ${result.warnings}`
        : '发布前检查未通过：按修法逐项处理，不要跳过阻断',
      result.passed ? 'ok' : 'danger',
      4200,
    )
    await refreshCurrent()
    await reloadPlans()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function runPlatformPrecheck(): Promise<void> {
  if (!state.current) return
  try {
    const result = await request<{ passed: boolean; raw_text: string }>(
      `/api/v1/publish/plans/${state.current.id}/platform-precheck`,
      { method: 'POST' },
    )
    toast(result.raw_text, result.passed ? 'ok' : 'danger', 5200)
    await refreshCurrent()
    await reloadPlans()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function refreshCurrent(): Promise<void> {
  if (!state.current) return
  state.current = await request<PlanDetail>(`/api/v1/publish/plans/${state.current.id}`)
  renderDrawer()
}

function syncAck(): void {
  const box = byId<HTMLInputElement>('ackBox')
  state.ack = box?.checked === true
  const ok = byId<HTMLButtonElement>('ackOk')
  if (ok) ok.disabled = !state.ack
  setText(
    'ackHint',
    state.ack ? '已勾选。确认后改动内容或时间会作废这次授权。' : '请先勾选已知悉，否则无法确认。',
  )
}

function openConfirm(): void {
  const plan = state.current
  if (!plan) return
  if (plan.local_status !== 'ready') {
    toast('只有待发状态才能确认发布；先跑预检 / 平台预检', 'warn', 4200)
    return
  }
  setText('confStore', state.store ? `${state.store.alias} · ${state.store.country}` : '—')
  setText('confAccount', accountLabel(plan.account_id))
  setText('confTime', `${timeText(plan.scheduled_at)} · ${plan.timezone ?? '时区待补'}`)
  const copy = String(plan.payload.copy ?? '').slice(0, 60)
  setText(
    'confContent',
    `${TYPE_LABEL[plan.content_type]} · ${plan.plan_no} · ${copy || '文案待补'}`,
  )
  const box = byId<HTMLInputElement>('ackBox')
  if (box) box.checked = false
  syncAck()
  shell().closeDrawer('dPlan')
  shell().openModal('mConfirm')
}

async function doConfirm(): Promise<void> {
  const plan = state.current
  if (!plan || !state.ack) return
  try {
    await request(`/api/v1/publish/plans/${plan.id}/authorize`, {
      method: 'POST',
      body: JSON.stringify({
        version: plan.version,
        acknowledged: true,
        authorized_by: '运营',
      }),
    })
    shell().closeModal('mConfirm')
    toast(
      `已授权定时发布：${timeText(plan.scheduled_at)}（${plan.timezone ?? '时区待补'}）。改动内容或时间会作废这次授权。`,
      'ok',
      5200,
    )
    await refreshCurrent()
    await reloadPlans()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

async function publishNow(planId: string): Promise<void> {
  try {
    const result = await request<PlanDetail>(`/api/v1/publish/plans/${planId}/publish-now`, {
      method: 'POST',
    })
    toast(
      result.receipt?.simulated
        ? `已发布（沙箱）：${result.receipt.platform_post_id} · 不是真实平台帖子`
        : `已触发发布：${STATUS_LABEL[result.local_status] ?? result.local_status}`,
      'ok',
      5200,
    )
    await reloadPlans()
    if (state.current?.id === planId) await refreshCurrent()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function revokePlan(planId: string): Promise<void> {
  try {
    await request(`/api/v1/publish/plans/${planId}/revoke`, { method: 'POST' })
    toast('授权已人工作废，退回待发', 'warn')
    await reloadPlans()
    if (state.current?.id === planId) await refreshCurrent()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function openReplan(): void {
  if (!state.current) return
  const input = byId<HTMLInputElement>('rpSchedule')
  if (input) {
    const date = new Date(Date.now() + 60 * 60 * 1000)
    const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    input.value = local.toISOString().slice(0, 16)
  }
  shell().closeDrawer('dPlan')
  shell().openModal('mReplan')
}

async function doReplan(): Promise<void> {
  if (!state.current) return
  const value = byId<HTMLInputElement>('rpSchedule')?.value ?? ''
  const timezone = byId<HTMLSelectElement>('rpTimezone')?.value ?? 'UTC'
  if (!value) {
    toast('重新排期必须给新时间', 'danger')
    return
  }
  try {
    await request(`/api/v1/publish/plans/${state.current.id}/reschedule`, {
      method: 'POST',
      body: JSON.stringify({ scheduled_at: new Date(value).toISOString(), timezone }),
    })
    shell().closeModal('mReplan')
    toast('已改排期：需重新跑预检并重新确认', 'warn', 4200)
    await refreshCurrent()
    await reloadPlans()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function openBackfill(): void {
  if (!state.current) return
  if (!['to_verify', 'publishing'].includes(state.current.local_status)) {
    toast('只有待核对 / 发布中的计划才能回填', 'warn')
    return
  }
  const input = byId<HTMLInputElement>('bfUrl')
  if (input) input.value = ''
  shell().closeDrawer('dPlan')
  shell().openModal('mBackfill')
}

async function doBackfill(): Promise<void> {
  if (!state.current) return
  const url = byId<HTMLInputElement>('bfUrl')?.value.trim() ?? ''
  if (!url) {
    toast('回填必须填帖子地址', 'danger')
    return
  }
  try {
    await request(`/api/v1/publish/plans/${state.current.id}/handoff-return`, {
      method: 'POST',
      body: JSON.stringify({ post_url: url }),
    })
    shell().closeModal('mBackfill')
    toast('人工回填已保存；不是 API 代发', 'ok')
    await refreshCurrent()
    await reloadPlans()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function openNewPlan(): void {
  if (!state.store) {
    toast('先选店铺：发布计划必须归属一个店铺', 'warn')
    return
  }
  const input = byId<HTMLInputElement>('npSchedule')
  if (input) {
    const date = new Date(Date.now() + 2 * 60 * 60 * 1000)
    date.setSeconds(0, 0)
    date.setMinutes(Math.ceil(date.getMinutes() / 5) * 5)
    const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    input.value = local.toISOString().slice(0, 16)
  }
  const copy = byId<HTMLTextAreaElement>('npCopy')
  if (copy) copy.value = ''
  shell().openModal('mNewPlan')
}

async function createDraft(): Promise<void> {
  if (!state.store) {
    toast('先选店铺', 'warn')
    return
  }
  const account = byId<HTMLSelectElement>('npAccount')?.value ?? ''
  if (!account) {
    toast('发布账号必填：先到配置管理建账号并授权', 'danger')
    return
  }
  const schedule = byId<HTMLInputElement>('npSchedule')?.value ?? ''
  if (!schedule) {
    toast('排期时间必填', 'danger')
    return
  }
  const media = (byId<HTMLInputElement>('npMedia')?.value ?? '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  const copy = byId<HTMLTextAreaElement>('npCopy')?.value.trim() ?? ''
  if (!copy) {
    toast('英文文案必填', 'danger')
    return
  }
  const hashtags = (byId<HTMLInputElement>('npHashtags')?.value ?? '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  try {
    const created = await request<Plan>('/api/v1/publish/plans', {
      method: 'POST',
      body: JSON.stringify({
        store_id: state.store.id,
        account_id: account,
        content_type: byId<HTMLSelectElement>('npType')?.value ?? 'video',
        source_kind: byId<HTMLSelectElement>('npSource')?.value ?? 'manual',
        channel: 'sandbox',
        scheduled_at: new Date(schedule).toISOString(),
        timezone: byId<HTMLSelectElement>('npTimezone')?.value ?? 'UTC',
        payload: {
          copy,
          hashtags,
          media: media.map((path) => ({ present: true, checksum_ok: false, path })),
          cover_ok: false,
          music: byId<HTMLSelectElement>('npMusic')?.value ?? 'none',
          disclosure: byId<HTMLSelectElement>('npDisclosure')?.value ?? 'none',
          ai_label: byId<HTMLSelectElement>('npAi')?.value ?? 'no',
          product_id: null,
          asset_key: media.join('|') || null,
        },
      }),
    })
    shell().closeModal('mNewPlan')
    toast(`已建草稿 ${created.plan_no}；先跑 12 项预检`, 'ok', 4200)
    await reloadPlans()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

async function exportCsv(): Promise<void> {
  if (!state.store) {
    toast('先选店铺', 'warn')
    return
  }
  const response = await fetch(`/api/v1/publish/export?store_id=${state.store.id}`, {
    method: 'POST',
    credentials: 'same-origin',
  })
  if (!response.ok) {
    toast('导出失败', 'danger')
    return
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `发布计划_${new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
  toast('已导出发布计划', 'ok')
}

function bindTable(): void {
  byId('planRows')?.addEventListener('click', (event) => {
    const target = (event.target as HTMLElement).closest('[data-plan]')
    const planId = target?.getAttribute('data-plan')
    const action = (event.target as HTMLElement).closest('[data-action]')?.getAttribute('data-action')
    if (!planId) return
    if (action === 'replan') {
      void openDetail(planId).then(openReplan)
    } else if (action === 'backfill') {
      void openDetail(planId).then(openBackfill)
    } else {
      void openDetail(planId)
    }
  })
}

function bindFilters(): void {
  for (const id of ['filterType', 'filterStatus', 'filterAccount']) {
    byId<HTMLSelectElement>(id)?.addEventListener('change', renderTable)
  }
}

function boot(): void {
  bindTable()
  bindFilters()
  void loadSession()
}

const globals = window as unknown as Record<string, unknown>
globals.toggleCap = () => {
  const bar = byId('capBar')
  if (!bar) return
  const hidden = bar.getAttribute('data-hidden') === '1'
  bar.setAttribute('data-hidden', hidden ? '0' : '1')
  setText('capToggle', hidden ? '收起' : '展开')
  const text = bar.querySelector('.n-title')?.nextSibling
  if (text) {
    text.textContent = hidden
      ? ' ① 无「仅自己可见」 ② 视频无 AI 生成标识字段 ③ 无付费合作披露参数。见计划详情「能力缺项」区。'
      : ' 已收起。平台三条能力缺项仍在计划详情里列出。'
  }
}
globals.reloadPlans = reloadPlans
globals.runPrecheck = runPrecheck
globals.runPlatformPrecheck = runPlatformPrecheck
globals.syncAck = syncAck
globals.openConfirm = openConfirm
globals.doConfirm = doConfirm
globals.openReplan = openReplan
globals.doReplan = doReplan
globals.openBackfill = openBackfill
globals.doBackfill = doBackfill
globals.openNewPlan = openNewPlan
globals.createDraft = createDraft
globals.exportCsv = exportCsv
globals.publishNow = publishNow
globals.revokePlan = revokePlan

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
