import { ApiError, currentSession, request } from '../api/client'

interface PrecheckItem {
  number: number
  name: string
  hard: boolean
  passed: boolean
  note: string
  fix: string
}

interface Listing {
  id: string
  store_id: string
  product_id: string
  title: string
  status: string
  version: number
  category_leaf: string | null
  price: string | null
  payload: {
    images?: Array<{ width: number; height: number }>
    attributes?: Record<string, unknown>
    category_required?: string[]
    skus?: Array<{ sku: string; variant: string }>
    sandbox_id?: string
    simulated?: boolean
    last_precheck?: {
      version: number
      total: number
      hard_fail: number
      reminders: number
      passed: boolean
      items: PrecheckItem[]
    }
  }
}

interface Product {
  id: string
  title: string
}

const STATUS: Record<string, { cls: string; label: string }> = {
  draft: { cls: 'muted', label: '草稿' },
  prechecked: { cls: 'info', label: '预检' },
  ready: { cls: 'ok', label: '可提交' },
  submitted: { cls: 'warn', label: '在途' },
  online: { cls: 'ok', label: '已上架' },
  rejected: { cls: 'danger', label: '被拒' },
  paused: { cls: 'muted', label: '暂停' },
}

const state = {
  storeId: '' as string,
  listings: [] as Listing[],
  products: [] as Product[],
  selected: null as Listing | null,
}

function shell(): { toast: (m: string, k?: string) => void } {
  return (window as unknown as { Shell: { toast: (m: string, k?: string) => void } }).Shell
}

function toast(message: string, kind = 'ok'): void {
  shell().toast(message, kind)
}

function esc(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  )
}

const tbody = document.querySelector<HTMLElement>('#lsTable tbody')

function counts(): Record<string, number> {
  const result: Record<string, number> = {}
  for (const item of state.listings) result[item.status] = (result[item.status] ?? 0) + 1
  return result
}

function readiness(item: Listing): { cls: string; label: string; note: string } {
  const pre = item.payload.last_precheck
  if (pre === undefined || pre.version !== item.version) {
    return { cls: 'muted', label: '未跑', note: '当前版本未预检' }
  }
  if (pre.passed) return { cls: 'ok', label: '通过', note: `硬错 0 · 提醒 ${pre.reminders}` }
  return { cls: 'danger', label: '拦住', note: `硬错 ${pre.hard_fail} · 提醒 ${pre.reminders}` }
}

function render(): void {
  if (tbody === null) return
  const c = counts()
  const set = (id: string, text: string): void => {
    const node = document.getElementById(id)
    if (node !== null) node.textContent = text
  }
  set('stepDraft', `${c.draft ?? 0} 条`)
  set('stepPre', `${c.prechecked ?? 0} 条`)
  set('stepReady', `${c.ready ?? 0} 条`)
  set('stepSubmitted', `${c.submitted ?? 0} 条`)
  set('stepOnline', `${c.online ?? 0} 条`)
  set('stepRejected', `${c.rejected ?? 0} 条`)
  set('stepPaused', `${c.paused ?? 0} 条`)
  set('kpiProducts', String(state.products.length))
  set('kpiProductsSub', '当前工作区商品')
  set('kpiListings', String(state.listings.length))
  set('kpiListingsSub', `${state.products.length - state.listings.length} 条商品还没草稿`)
  set('kpiReady', String(c.ready ?? 0))
  set('kpiOnline', String(c.online ?? 0))
  const finished = (c.online ?? 0) + (c.rejected ?? 0)
  set('kpiRate', finished === 0 ? '—' : `${Math.round(((c.online ?? 0) * 100) / finished)}%`)

  const statusFilter = document.querySelector<HTMLSelectElement>('#lsStatus')?.value ?? 'all'
  const keyword = (document.querySelector<HTMLInputElement>('#lsSearch')?.value ?? '').trim().toLowerCase()
  const filtered = state.listings.filter((item) => {
    const filterStatus = statusFilter === 'precheck' ? 'prechecked' : statusFilter
    if (statusFilter !== 'all' && item.status !== filterStatus) return false
    if (keyword && !`${item.id} ${item.product_id} ${item.title}`.toLowerCase().includes(keyword)) return false
    return true
  })
  if (filtered.length === 0) {
    tbody.innerHTML = '<tr id="lsEmpty"><td colspan="8" class="tbl-empty">还没有 Listing。先从商品生成草稿。</td></tr>'
  } else {
    tbody.innerHTML = filtered
      .map((item) => {
        const status = STATUS[item.status] ?? STATUS.draft
        const ready = readiness(item)
        const images = item.payload.images?.length ?? 0
        return `<tr data-key="${esc(item.id)}" data-s="${esc(item.status)}">
          <td class="mono">${esc(item.id.slice(0, 8))}</td>
          <td><div class="mono" style="font-size:11px">#${esc(item.product_id.slice(0, 8))}</div><div class="dim" style="font-size:11px">商品</div></td>
          <td>${esc(item.title)}</td>
          <td><span class="badge ${status.cls}">${status.label}</span></td>
          <td><span class="badge ${ready.cls}">${ready.label}</span><div class="dim" style="font-size:10.5px;margin-top:3px">${ready.note}</div></td>
          <td class="num">${images}/9</td>
          <td class="mono">v${item.version}</td>
          <td><button class="btn sm ghost" data-detail="${esc(item.id)}">详情</button></td>
        </tr>`
      })
      .join('')
  }
  if (state.selected !== null) renderPanel(state.selected)
}

function renderPanel(item: Listing): void {
  const status = STATUS[item.status] ?? STATUS.draft
  const sub = document.getElementById('dtSub')
  if (sub !== null) sub.textContent = item.id.slice(0, 8)
  const badge = document.getElementById('dtStatus')
  if (badge !== null) {
    badge.className = `badge ${status.cls}`
    badge.textContent = status.label
  }
  const pre = item.payload.last_precheck
  const checks = pre?.version === item.version ? pre.items : []
  const body = document.getElementById('dtBody')
  if (body !== null) {
    body.innerHTML = `
      <div class="kv" style="grid-template-columns:88px minmax(0,1fr);row-gap:8px">
        <dt>标题</dt><dd>${esc(item.title)}</dd>
        <dt>类目</dt><dd>${item.category_leaf ? esc(item.category_leaf) : '待补'}</dd>
        <dt>价格</dt><dd class="mono">${item.price === null ? '待补' : `$${(Number(item.price) / 100).toFixed(2)}`}</dd>
        <dt>属性</dt><dd>${Object.keys(item.payload.attributes ?? {}).length} 项</dd>
        <dt>平台引用</dt><dd class="mono">${item.payload.sandbox_id ? esc(item.payload.sandbox_id) : '—'}</dd>
        <dt>版本</dt><dd class="mono">v${item.version}</dd>
      </div>
      <div class="hr"></div>
      <div class="card-title" style="margin-bottom:8px">预检结果 <span class="sub">${checks.length} 项 · 硬错 ${pre?.hard_fail ?? '—'}</span></div>
      ${checks.length === 0 ? '<div class="empty">当前版本尚未预检</div>' : checks.map((check) => `<div class="evidence-row"><span class="badge ${check.passed ? 'ok' : check.hard ? 'danger' : 'warn'}">${check.passed ? '通过' : check.hard ? '拦住' : '提醒'}</span> <b>${check.number}</b> ${esc(check.name)} <span class="dim">${esc(check.note || check.fix)}</span></div>`).join('')}
    `
  }
  const actions = document.getElementById('dtActions')
  if (actions !== null) {
    const buttons: Array<[string, string]> = [['预检', 'precheck']]
    if (item.status === 'prechecked' || item.status === 'draft') buttons.push(['放行', 'ready'])
    if (item.status === 'ready') buttons.push(['提交', 'submit'])
    if (item.status === 'ready' || item.status === 'submitted' || item.status === 'online') buttons.push(['暂停', 'pause'])
    if (item.status === 'paused') buttons.push(['恢复', 'resume'])
    if (item.status === 'submitted') buttons.push(['同步', 'sync'])
    actions.innerHTML = buttons
      .map(([label, action]) => `<button class="btn sm ${action === 'submit' ? 'primary' : 'ghost'}" data-action="${action}">${label}</button>`)
      .join('')
  }
}

async function act(item: Listing, action: string): Promise<void> {
  try {
    switch (action) {
      case 'precheck':
        await request(`/api/v1/listings/${item.id}/precheck`, { method: 'POST' })
        break
      case 'ready':
        await request(`/api/v1/listings/${item.id}/ready`, {
          method: 'POST',
          body: JSON.stringify({ version: item.version }),
        })
        break
      case 'submit':
        await request(`/api/v1/listings/${item.id}/submit`, { method: 'POST' })
        break
      case 'pause':
        await request(`/api/v1/listings/${item.id}/pause`, { method: 'POST' })
        break
      case 'resume':
        await request(`/api/v1/listings/${item.id}/resume`, { method: 'POST' })
        break
      case 'sync':
        await request(`/api/v1/listings/${item.id}/sync`, { method: 'POST' })
        break
    }
    toast('操作完成', 'ok')
    await load()
    if (state.selected !== null) {
      state.selected = state.listings.find((row) => row.id === state.selected?.id) ?? null
      if (state.selected !== null) renderPanel(state.selected)
    }
  } catch (caught) {
    toast(caught instanceof ApiError ? caught.body.message : '操作失败', 'warn')
  }
}

async function load(): Promise<void> {
  try {
    const session = await currentSession()
    if (session.store === null) {
      if (tbody !== null) tbody.innerHTML = '<tr><td colspan="8" class="tbl-empty">先选择店铺</td></tr>'
      return
    }
    state.storeId = session.store.id
    const payload = await request<{ items: Listing[] }>(
      `/api/v1/listings?store_id=${state.storeId}`,
    )
    state.listings = payload.items
    state.selected = state.listings[0] ?? null
    render()
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 401) return
    toast('Listing 加载失败', 'danger')
  }
}

async function loadProducts(): Promise<void> {
  try {
    const payload = await request<{ items: Product[] }>('/api/v1/products?tab=all&page=1&page_size=100')
    state.products = payload.items
    const select = document.querySelector<HTMLSelectElement>('#oneSelect')
    if (select !== null) {
      select.innerHTML = state.products
        .map((item) => `<option value="${esc(item.id)}">${esc(item.title)}</option>`)
        .join('')
      if (state.products.length === 0) select.innerHTML = '<option value="">没有商品</option>'
    }
    render()
  } catch {
    /* 商品列表失败不阻塞页面 */
  }
}

async function generate(productId: string): Promise<void> {
  if (productId === '' || state.storeId === '') {
    toast('先选择商品和店铺', 'warn')
    return
  }
  try {
    const result = await request<{ reused: boolean }>('/api/v1/listings', {
      method: 'POST',
      body: JSON.stringify({ store_id: state.storeId, product_id: productId }),
    })
    toast(result.reused ? '已存在该商品的 Listing' : '已生成草稿', 'ok')
    await load()
  } catch (caught) {
    toast(caught instanceof ApiError ? caught.body.message : '生成失败', 'warn')
  }
}

async function batch(action: string): Promise<void> {
  const targets = state.listings.filter((item) => {
    if (action === 'precheck') return true
    if (action === 'ready')
      return item.status === 'prechecked' && item.payload.last_precheck?.version === item.version && item.payload.last_precheck.passed === true
    if (action === 'submit') return item.status === 'ready'
    if (action === 'sync') return item.status === 'submitted'
    return false
  })
  if (targets.length === 0) {
    toast('没有可执行的行', 'warn')
    return
  }
  for (const item of targets) {
    try {
      if (action === 'precheck') {
        await request(`/api/v1/listings/${item.id}/precheck`, { method: 'POST' })
      } else if (action === 'ready') {
        await request(`/api/v1/listings/${item.id}/ready`, {
          method: 'POST',
          body: JSON.stringify({ version: item.version }),
        })
      } else if (action === 'submit') {
        await request(`/api/v1/listings/${item.id}/submit`, { method: 'POST' })
      } else if (action === 'sync') {
        await request(`/api/v1/listings/${item.id}/sync`, { method: 'POST' })
      }
    } catch {
      /* 逐条失败不阻塞其余 */
    }
  }
  toast(`已执行 ${targets.length} 条`, 'ok')
  await load()
}

function exportCsv(): void {
  const header = ['ID', '商品', '标题', '状态', 'Readiness', '图', '版本', '店铺']
  const lines = [header.join(',')]
  for (const item of state.listings) {
    lines.push(
      [item.id, item.product_id, item.title, item.status, readiness(item).label, item.payload.images?.length ?? 0, item.version, state.storeId]
        .map((value) => `"${String(value).replaceAll('"', '""')}"`)
        .join(','),
    )
  }
  const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14)
  const blob = new Blob([`﻿${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' })
  const anchor = document.createElement('a')
  anchor.href = URL.createObjectURL(blob)
  anchor.download = `W6v2_TikTok上架_默认_${stamp}.csv`
  anchor.click()
  URL.revokeObjectURL(anchor.href)
  toast(`已导出 ${state.listings.length} 行`, 'ok')
}

declare global {
  interface Window {
    filterLs: () => void
  }
}
window.filterLs = render

document.querySelector('#lsStatus')?.addEventListener('change', render)
document.querySelector('#lsSearch')?.addEventListener('input', render)
tbody?.addEventListener('click', (event) => {
  const target = (event.target as HTMLElement).closest<HTMLElement>('[data-detail]')
  if (target === null) return
  const item = state.listings.find((row) => row.id === target.getAttribute('data-detail'))
  if (item !== undefined) {
    state.selected = item
    renderPanel(item)
  }
})
document.getElementById('dtActions')?.addEventListener('click', (event) => {
  const target = (event.target as HTMLElement).closest<HTMLElement>('[data-action]')
  if (target !== null && state.selected !== null) void act(state.selected, target.getAttribute('data-action') ?? '')
})
document.getElementById('genDraft')?.addEventListener('click', () => {
  const id = document.querySelector<HTMLSelectElement>('#oneSelect')?.value ?? ''
  void generate(id)
})
document.getElementById('genOne')?.addEventListener('click', () => {
  const id = document.querySelector<HTMLSelectElement>('#oneSelect')?.value ?? ''
  void generate(id)
})
document.getElementById('precheckAll')?.addEventListener('click', () => void batch('precheck'))
document.getElementById('readyAll')?.addEventListener('click', () => void batch('ready'))
document.getElementById('submitAll')?.addEventListener('click', () => void batch('submit'))
document.getElementById('syncAll')?.addEventListener('click', () => void batch('sync'))
document.getElementById('exportLs')?.addEventListener('click', exportCsv)

void loadProducts()
void load()
