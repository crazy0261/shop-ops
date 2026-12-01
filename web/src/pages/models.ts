import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
}

interface Call {
  id: string
  store_id: string | null
  capability: string
  model: string
  is_primary: boolean
  switch_reason: string | null
  request_digest: string
  response_digest: string | null
  request_summary: string | null
  response_summary: string | null
  status: string
  latency_ms: number | null
  cost_cents: number
  created_at: string
  mock: boolean
}

interface CallDetail extends Call {
  vendor: string | null
}

const STATUS_LABEL: Record<string, string> = {
  success: '成功',
  failed: '失败',
  manual: '转人工',
  mock: 'MOCK · 演示',
}
const STATUS_CLS: Record<string, string> = {
  success: 'ok',
  failed: 'danger',
  manual: 'danger',
  mock: 'info',
}
const SWITCH_LABEL: Record<string, string> = {
  error: '报错',
  rate_limit: '限流',
  timeout: '超时',
}

const state = {
  calls: [] as Call[],
  total: 0,
  page: 1,
  pageSize: 50,
  capability: '',
  status: '',
  storeId: '',
  keyword: '',
  expanded: '' as string,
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

function timeText(iso: string): string {
  return iso.slice(5, 19).replace('T', ' ')
}

function money(cents: number): string {
  return `¥${(cents / 100).toFixed(2)}`
}

async function loadOptions(): Promise<void> {
  try {
    const types = await request<{ items: string[] }>('/api/v1/platform/models/task-types')
    const select = byId<HTMLSelectElement>('mfAbility')
    if (select) {
      select.innerHTML =
        '<option value="">全部能力</option>' +
        types.items.map((item) => `<option value="${esc(item)}">${esc(item)}</option>`).join('')
    }
  } catch {
    /* 能力清单缺失时仍可看记录 */
  }
  try {
    const stores = await request<{ items: Array<{ id: string; alias: string }> }>(
      '/api/v1/settings/stores',
    )
    const select = byId<HTMLSelectElement>('mfStore')
    if (select) {
      select.innerHTML =
        '<option value="">全部店铺</option>' +
        stores.items.map((item) => `<option value="${item.id}">${esc(item.alias)}</option>`).join('')
    }
  } catch {
    /* 无店铺时只显示全局调用 */
  }
}

async function loadCalls(): Promise<void> {
  const params = new URLSearchParams({
    page: String(state.page),
    page_size: String(state.pageSize),
  })
  if (state.capability) params.set('capability', state.capability)
  if (state.status) params.set('status', state.status)
  if (state.storeId) params.set('store_id', state.storeId)
  try {
    const data = await request<{ items: Call[]; total: number }>(
      `/api/v1/platform/models/calls?${params.toString()}`,
    )
    state.calls = data.items
    state.total = data.total
    render()
  } catch (caught) {
    toast(caught instanceof ApiError ? caught.body.message : '记录加载失败', 'danger', 4200)
  }
}

function visibleCalls(): Call[] {
  if (!state.keyword) return state.calls
  const keyword = state.keyword.toLowerCase()
  return state.calls.filter(
    (call) =>
      call.model.toLowerCase().includes(keyword) ||
      call.capability.toLowerCase().includes(keyword),
  )
}

function render(): void {
  const rows = byId('modelRows')
  const calls = visibleCalls()
  setText('mcnt', String(state.total))
  setText(
    'mPageInfo',
    `第 ${state.page} 页 · 每页 ${state.pageSize} · 当前显示 ${calls.length} 条 · 共 ${state.total} 条`,
  )
  if (!rows) return
  if (calls.length === 0) {
    rows.innerHTML = '<tr><td colspan="9" class="tbl-empty">没有符合条件的调用记录</td></tr>'
    return
  }
  rows.innerHTML = calls
    .map((call) => {
      const switchText = call.switch_reason
        ? esc(SWITCH_LABEL[call.switch_reason] ?? call.switch_reason)
        : '—'
      return `<tr data-call="${call.id}">
        <td class="mono" style="font-size:11px">${esc(timeText(call.created_at))}</td>
        <td>${esc(call.capability)}</td>
        <td class="mono">${esc(call.model)}${call.mock ? ' <span class="badge info">MOCK</span>' : ''}</td>
        <td>${call.is_primary ? '主用' : '<span class="badge warn">备用</span>'}</td>
        <td class="dim">${switchText}</td>
        <td><span class="badge ${STATUS_CLS[call.status] ?? 'muted'}">${esc(STATUS_LABEL[call.status] ?? call.status)}</span></td>
        <td class="num">${call.latency_ms === null ? '—' : `${call.latency_ms} ms`}</td>
        <td class="num">${money(call.cost_cents)}</td>
        <td><button class="linkbtn" data-detail="${call.id}">${state.expanded === call.id ? '收起' : '详情'}</button></td>
      </tr>`
    })
    .join('')
}

async function toggleDetail(callId: string): Promise<void> {
  if (state.expanded === callId) {
    state.expanded = ''
    render()
    return
  }
  try {
    const detail = await request<CallDetail>(`/api/v1/platform/models/calls/${callId}`)
    state.expanded = callId
    render()
    const row = document.querySelector<HTMLElement>(`#modelRows tr[data-call="${callId}"]`)
    if (!row) return
    const extra = document.createElement('tr')
    extra.className = 'det'
    extra.innerHTML = `<td colspan="9" style="background:#141418">
      <div class="kv" style="grid-template-columns:96px minmax(0,1fr);font-size:11.5px">
        <dt>店铺</dt><dd class="mono">${esc(detail.store_id ?? '全局 / 未归属')}</dd>
        <dt>请求摘要</dt><dd>${esc(detail.request_summary ?? '—')}</dd>
        <dt>响应摘要</dt><dd>${esc(detail.response_summary ?? '—')}</dd>
        <dt>请求哈希</dt><dd class="mono" style="word-break:break-all">${esc(detail.request_digest)}</dd>
        <dt>响应哈希</dt><dd class="mono" style="word-break:break-all">${esc(detail.response_digest ?? '—')}</dd>
        <dt>切换原因</dt><dd>${esc(detail.switch_reason ?? '—')}</dd>
      </div>
      <div class="hint" style="margin-top:6px">只存摘要与哈希；完整提示词与密钥不落库、不显示。</div>
    </td>`
    row.insertAdjacentElement('afterend', extra)
  } catch (caught) {
    toast(caught instanceof ApiError ? caught.body.message : '详情加载失败', 'danger', 4200)
  }
}

function exportCalls(): void {
  const lines = ['时间,能力,模型,主备,切换原因,结果,延迟ms,费用分,店铺']
  for (const call of visibleCalls()) {
    lines.push(
      [
        call.created_at,
        call.capability,
        call.model,
        call.is_primary ? '主用' : '备用',
        call.switch_reason ?? '',
        call.status,
        call.latency_ms ?? '',
        call.cost_cents,
        call.store_id ?? '',
      ]
        .map((value) => `"${String(value).replace(/"/g, '""')}"`)
        .join(','),
    )
  }
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `模型账单_${new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
  toast(`已导出 ${visibleCalls().length} 条记录`, 'ok')
}

function bindFilters(): void {
  byId<HTMLSelectElement>('mfAbility')?.addEventListener('change', (event) => {
    state.capability = (event.target as HTMLSelectElement).value
    state.page = 1
    void loadCalls()
  })
  byId<HTMLSelectElement>('mfStatus')?.addEventListener('change', (event) => {
    state.status = (event.target as HTMLSelectElement).value
    state.page = 1
    void loadCalls()
  })
  byId<HTMLSelectElement>('mfStore')?.addEventListener('change', (event) => {
    state.storeId = (event.target as HTMLSelectElement).value
    state.page = 1
    void loadCalls()
  })
  byId<HTMLSelectElement>('mfSize')?.addEventListener('change', (event) => {
    state.pageSize = Number((event.target as HTMLSelectElement).value)
    state.page = 1
    void loadCalls()
  })
  byId<HTMLInputElement>('mfKw')?.addEventListener('input', (event) => {
    state.keyword = (event.target as HTMLInputElement).value.trim()
    state.page = 1
    render()
  })
}

function boot(): void {
  bindFilters()
  byId('modelRows')?.addEventListener('click', (event) => {
    const id = (event.target as HTMLElement).closest<HTMLElement>('[data-detail]')?.getAttribute('data-detail')
    if (id) void toggleDetail(id)
  })
  void (async () => {
    await loadOptions()
    await loadCalls()
  })()
}

const globals = window as unknown as Record<string, unknown>
globals.exportCalls = exportCalls

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
