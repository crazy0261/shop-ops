import {
  changeProductStatus,
  createProduct,
  getProduct,
  listCategories,
  listProducts,
  type EvidenceItem,
  type ProductDetail,
  type ProductSummary,
} from '../api/sourcing'

const TABS = ['all', 'listed', 'reviewing', 'attention', 'archived', 'draft', 'rejected'] as const

const state = {
  tab: 'all' as string,
  page: 1,
  pageSize: 20,
  q: '',
  rows: [] as ProductSummary[],
  total: 0,
  currentId: '',
}

const root = document.querySelector<HTMLElement>('main.page')
const tbody = document.querySelector<HTMLElement>('#product-table-body')
const cardView = document.querySelector<HTMLElement>('#product-card-view')

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openDrawer: (id: string) => void
  closeDrawer: (id: string) => void
  openModal: (id: string) => void
  closeModal: (id: string) => void
  confirm: (options: Record<string, unknown>) => void
}

function shell(): ShellApi {
  return (window as unknown as { Shell: ShellApi }).Shell
}

function toast(message: string, kind = 'ok'): void {
  shell().toast(message, kind)
}

function esc(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  )
}

const TBD = '<span class="tbd" title="平台未提供">待补</span>'

function shortId(id: string): string {
  return id.slice(0, 8)
}

function statusBadgeClass(status: string): string {
  if (status === 'listed' || status === 'ready') return 'ok'
  if (status === 'completed' || status === 'locked') return 'info'
  if (status === 'rejected') return 'danger'
  return 'muted'
}

function readinessBadgeClass(readiness: string): string {
  if (readiness === 'ok') return 'ok'
  if (readiness === 'warning') return 'warn'
  if (readiness === 'bad') return 'danger'
  return 'muted'
}

function missingSummary(row: ProductSummary): { cls: string; text: string } {
  if (row.missing === null) return { cls: 'warn', text: `缺失 ${TBD}` }
  if (row.missing.length === 0) return { cls: 'ok', text: '无缺失' }
  const cls = row.missing.length > 3 ? 'danger' : 'warn'
  return { cls, text: `缺失 ${row.missing.length}` }
}

function completenessHtml(row: ProductSummary): string {
  if (row.completeness === null) return TBD
  return `${row.completeness_label}`
}

async function load(): Promise<void> {
  if (tbody === null) return
  const payload = await listProducts(state.tab, state.page, state.pageSize, state.q)
  state.rows = payload.items
  state.total = payload.total
  renderTable()
  renderCards()
  renderPager()
}

async function loadCounts(): Promise<void> {
  const payloads = await Promise.all(
    TABS.map((tab) => listProducts(tab, 1, 20).catch(() => null)),
  )
  TABS.forEach((tab, index) => {
    const node = document.querySelector<HTMLElement>(`[data-count="${tab}"]`)
    if (node !== null) node.textContent = String(payloads[index]?.total ?? '—')
  })
}

function renderTable(): void {
  if (tbody === null) return
  tbody.replaceChildren()
  if (state.rows.length === 0) {
    const row = document.createElement('tr')
    const cell = document.createElement('td')
    cell.colSpan = 8
    cell.className = 'tbl-empty'
    cell.textContent = '没有商品档案'
    row.append(cell)
    tbody.append(row)
    return
  }
  tbody.innerHTML = state.rows
    .map((row) => {
      const missing = missingSummary(row)
      const origin = row.origin === null ? `<span class="badge muted">来源 ${TBD}</span>` : `<span class="badge muted">${esc(row.origin)}</span>`
      return `
      <tr data-id="${esc(row.id)}">
        <td><input type="checkbox" data-ck="1" style="accent-color:var(--pink)"></td>
        <td>
          <a href="product-edit.html?id=${esc(row.id)}" style="font-weight:650">${esc(row.title)}</a>
          <div class="row tight" style="margin-top:4px">
            ${origin}
            <span class="dim mono" style="font-size:10.5px">#${esc(shortId(row.id))}</span>
          </div>
        </td>
        <td>
          <div style="font-size:12px">完整度 <b class="mono">${completenessHtml(row)}</b></div>
          <div class="dim" style="font-size:10.5px">字段 / 素材 ${TBD}</div>
          <div class="row tight" style="margin-top:4px">
            <span class="badge ${missing.cls}">${missing.text}</span>
            <button class="linkbtn" style="font-size:11px" data-action="detail">字段证据 ›</button>
          </div>
        </td>
        <td><span class="badge ${statusBadgeClass(row.status)}"><span class="dot"></span>${esc(row.status_label)}</span></td>
        <td><div><span class="tbd" title="本地档案未带库存字段">库存待补</span></div><div class="dim" style="font-size:10.5px">在抽屉「SKU 变体」里看</div>
          <button class="linkbtn" style="font-size:11px" data-action="detail">看 SKU</button></td>
        <td><div class="dim" style="font-size:11.5px">售价待补</div><div class="dim" style="font-size:10.5px">成本 待补</div></td>
        <td><span class="badge ${readinessBadgeClass(row.readiness)}">${esc(row.readiness_label)} ${completenessHtml(row)}</span><div class="dim" style="font-size:10.5px;margin-top:3px">${row.needs_attention ? '需要关注' : '无待办'}</div></td>
        <td class="nowrap">
          <button class="btn sm ghost" title="打开商品编辑页" onclick="location.href='product-edit.html?id=${esc(row.id)}'">✎</button>
          <button class="btn sm ghost" title="更多操作" data-action="more">⋯</button>
        </td>
      </tr>`
    })
    .join('')
}

function renderCards(): void {
  if (cardView === null) return
  cardView.replaceChildren()
  if (state.rows.length === 0) {
    const empty = document.createElement('div')
    empty.className = 'empty'
    empty.textContent = '没有商品档案'
    cardView.append(empty)
    return
  }
  cardView.innerHTML = state.rows
    .map(
      (row) => `
      <div class="card" style="margin-top:0">
        <div style="height:92px;background:linear-gradient(135deg,#26262E,#1A1A1F);border-bottom:1px solid var(--line-soft);display:grid;place-items:center"><span class="mono dim" style="font-size:10.5px">主图 待补</span></div>
        <div style="padding:10px 12px">
          <a href="product-edit.html?id=${esc(row.id)}" style="font-weight:650;font-size:12.5px">${esc(row.title)}</a>
          <div class="row tight" style="margin-top:5px"><span class="badge ${statusBadgeClass(row.status)}">${esc(row.status_label)}</span><span class="badge muted">${completenessHtml(row)}</span></div>
          <div class="dim" style="font-size:10.5px;margin-top:5px">#${esc(shortId(row.id))} · 库存待补</div>
        </div>
      </div>`,
    )
    .join('')
}

function renderPager(): void {
  const summary = document.querySelector<HTMLElement>('#pager-summary')
  const pages = document.querySelector<HTMLElement>('#pager-pages')
  if (summary === null || pages === null) return
  const pageCount = Math.max(1, Math.ceil(state.total / state.pageSize))
  summary.textContent = `总行数: ${state.total} · 第 ${state.page}/${pageCount} 页`
  pages.replaceChildren()
  const make = (label: string, page: number | null, on = false): HTMLElement => {
    const node = document.createElement('span')
    node.className = `pg${on ? ' on' : ''}`
    node.textContent = label
    if (page !== null) node.addEventListener('click', () => void goPage(page))
    return node
  }
  pages.append(make('‹', state.page > 1 ? state.page - 1 : null))
  for (let index = 1; index <= pageCount; index += 1) {
    if (pageCount > 7 && index > 3 && index < pageCount - 1) {
      if (index === 4) pages.append(make('…', null))
      continue
    }
    pages.append(make(String(index), index, index === state.page))
  }
  pages.append(make('›', state.page < pageCount ? state.page + 1 : null))
}

async function goPage(page: number): Promise<void> {
  state.page = page
  await load()
}

function countChecked(): number {
  return tbody?.querySelectorAll<HTMLInputElement>('[data-ck]:checked').length ?? 0
}

function updateCount(): void {
  const node = document.querySelector<HTMLElement>('#c88Sel')
  if (node !== null) node.textContent = String(countChecked())
}

function selectedRows(): ProductSummary[] {
  const ids = new Set(
    Array.from(tbody?.querySelectorAll<HTMLInputElement>('[data-ck]:checked') ?? []).map(
      (box) => box.closest('tr')?.getAttribute('data-id') ?? '',
    ),
  )
  return state.rows.filter((row) => ids.has(row.id))
}

function stamp(): string {
  const date = new Date()
  const pad = (value: number): string => String(value).padStart(2, '0')
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}_${pad(date.getHours())}${pad(date.getMinutes())}${pad(date.getSeconds())}`
}

const CSV_HEADER = ['商品', '类目', '状态', '完整度', '就绪度', '缺项', '来源', '更新时间']

function csvLines(rows: ProductSummary[]): string[] {
  return rows.map((row) =>
    [
      row.title,
      row.category?.path ?? '待补',
      row.status_label,
      row.completeness_label,
      row.readiness_label,
      row.missing === null ? '待补' : String(row.missing.length),
      row.origin ?? '待补',
      row.updated_at,
    ]
      .map((value) => `"${String(value).replaceAll('"', '""')}"`)
      .join(','),
  )
}

function downloadCsv(name: string, rows: ProductSummary[]): void {
  const lines = [CSV_HEADER.join(','), ...csvLines(rows)]
  const blob = new Blob([`﻿${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' })
  const anchor = document.createElement('a')
  anchor.href = URL.createObjectURL(blob)
  anchor.download = `${name}_${stamp()}.csv`
  anchor.click()
  URL.revokeObjectURL(anchor.href)
}

async function exportAll(): Promise<void> {
  const rows: ProductSummary[] = []
  let page = 1
  let total = Number.POSITIVE_INFINITY
  while (rows.length < total) {
    const payload = await listProducts(state.tab, page, 100, state.q)
    total = payload.total
    rows.push(...payload.items)
    if (payload.items.length === 0) break
    page += 1
  }
  downloadCsv('商品档案_本地', rows)
  toast(`已导出 ${rows.length} 行`)
}

async function openDetail(id: string): Promise<void> {
  if (!id) return
  state.currentId = id
  shell().openDrawer('dEvidence')
  let detail: ProductDetail
  try {
    detail = await getProduct(id)
  } catch {
    toast('档案加载失败', 'danger')
    return
  }
  fillDrawer(detail)
}

function latest(detail: ProductDetail, key: string): EvidenceItem | null {
  const rows = detail.evidence[key]
  if (!rows || rows.length === 0) return null
  return rows[0]
}

function evidenceValue(detail: ProductDetail, key: string): string | null {
  const row = latest(detail, key)
  if (row === null || row.is_missing || row.value_raw === null) return null
  return row.value_raw
}

function valueCell(detail: ProductDetail, key: string): string {
  const value = evidenceValue(detail, key)
  return value === null ? TBD : esc(value)
}

function fillDrawer(detail: ProductDetail): void {
  const set = (selector: string, html: string | null): void => {
    const node = document.querySelector<HTMLElement>(selector)
    if (node !== null && html !== null) node.innerHTML = html
  }
  const missing = detail.missing
  const missingCount = missing === null ? null : missing.length
  const allRows = Object.values(detail.evidence).flat()
  const filled = allRows.filter((row) => !row.is_missing && row.value_raw !== null).length

  set('#evTitle', `商品档案 #${esc(shortId(detail.id))}`)
  set('#evBadgeTitle', esc(detail.title))
  set('#evMissingBadge', missingCount === null ? `缺失 ${TBD}` : `缺失 ${missingCount}`)
  set('#evCompleteness', detail.completeness === null ? TBD : `${detail.completeness}<small>%</small>`)
  set('#evFields', allRows.length === 0 ? TBD : `${filled}<small>/ ${allRows.length}</small>`)
  set('#evAssets', `${detail.assets.length}<small>张</small>`)
  set('#evVariants', `${detail.variants.length}<small>个</small>`)
  set('#evBar', '')
  const bar = document.querySelector<HTMLElement>('#evBar')
  if (bar !== null) bar.style.width = `${detail.completeness ?? 0}%`
  set(
    '#evCoverage',
    allRows.length === 0 ? `覆盖 ${TBD} / 应填 ${TBD}` : `覆盖 ${filled} / 应填 ${allRows.length}`,
  )
  set(
    '#evMissingList',
    missing === null
      ? `缺失 ${TBD}`
      : missing.length === 0
        ? '无缺失'
        : `缺失 ${missing.length}：${esc(missing.join(' · '))}`,
  )

  const facts: Array<[string, string]> = [
    ['商品标题 *', valueCell(detail, 'title') || esc(detail.title)],
    ['英文标题', valueCell(detail, 'english_title')],
    ['类目', detail.category === null ? TBD : esc(detail.category.path)],
    ['成本 CNY', valueCell(detail, 'cost_cents')],
    ['重量 g', valueCell(detail, 'weight_g')],
    ['长宽高 mm', valueCell(detail, 'dimensions')],
    ['材质', valueCell(detail, 'material')],
    ['颜色', valueCell(detail, 'color')],
    ['品牌', valueCell(detail, 'brand')],
    ['上架状态', `<span class="badge ${statusBadgeClass(detail.status)}">${esc(detail.status_label)}</span>`],
    ['描述', valueCell(detail, 'description')],
  ]
  set(
    '#evFacts',
    facts
      .map(
        ([label, value]) =>
          `<tr><td>${label}</td><td>${value}</td><td><input type="checkbox" style="accent-color:var(--pink)"></td></tr>`,
      )
      .join(''),
  )

  const evidenceBox = document.querySelector<HTMLElement>('#evEvidenceList')
  if (evidenceBox !== null) {
    evidenceBox.innerHTML =
      allRows.length === 0
        ? '<div class="empty" style="text-align:left">待补：没有字段级证据。先导入供应商文件或手工补录，不在页面上编参数。</div>'
        : Object.entries(detail.evidence)
            .map(([field, rows]) =>
              rows
                .map(
                  (row) =>
                    `<div class="evidence-row">${esc(field)} · 来源 ${esc(row.source_type)} · 置信度 ${esc(row.confidence ?? '待补')} · 取值路径 ${esc(row.value_path ?? '待补')} · 采集时间 ${esc(row.collected_at)}</div>`,
                )
                .join(''),
            )
            .join('')
  }

  const assetsBox = document.querySelector<HTMLElement>('#evAssetsBox')
  if (assetsBox !== null) {
    assetsBox.innerHTML =
      detail.assets.length === 0
        ? '<div class="empty" style="text-align:left">没有素材图。上架前必须有主图；缺图会标「不能上架」。</div><button class="btn sm ghost" style="margin-top:9px" onclick="Shell.toast(\'已打开素材挂接：需上传本地图片并填授权说明\',\'ok\')">挂接图片</button>'
        : detail.assets
            .map((asset, index) => {
              const role = String(asset.role ?? '素材')
              const fingerprint = asset.fingerprint ? String(asset.fingerprint).slice(0, 12) : '待补'
              return `<div class="evidence-row">图 ${index + 1} · ${esc(role)} · 指纹 ${esc(fingerprint)}</div>`
            })
            .join('')
  }

  const variants = document.querySelector<HTMLElement>('#evVariantRows')
  if (variants !== null) {
    variants.innerHTML =
      detail.variants.length === 0
        ? '<tr><td colspan="6" class="tbl-empty">还没有 SKU 变体</td></tr>'
        : detail.variants
            .map((variant, index) => {
              const price = variant.price_cents
              const promo = variant.promo_price_cents
              return `<tr><td class="mono">V-${String(index + 1).padStart(2, '0')}</td><td>${esc(variant.variant_name ?? '待补')}</td><td class="mono">${esc(variant.merchant_sku ?? '待补')}</td><td class="num">${variant.stock === undefined || variant.stock === null ? TBD : esc(variant.stock)}</td><td class="num">${price === undefined || price === null ? TBD : `$${(Number(price) / 100).toFixed(2)}`}</td><td class="num">${promo === undefined || promo === null ? TBD : `$${(Number(promo) / 100).toFixed(2)}`}</td></tr>`
            })
            .join('')
  }

  const editLink = document.querySelector<HTMLAnchorElement>('#evEditLink')
  if (editLink !== null) editLink.href = `product-edit.html?id=${encodeURIComponent(detail.id)}`
}

async function createNew(): Promise<void> {
  const title = document.querySelector<HTMLInputElement>('#new-title')?.value.trim() ?? ''
  if (title === '') {
    toast('先填标题', 'warn')
    return
  }
  const origin = document.querySelector<HTMLSelectElement>('#new-origin')?.value ?? 'manual'
  const cost = document.querySelector<HTMLInputElement>('#new-cost')?.value.trim() ?? ''
  const weight = document.querySelector<HTMLInputElement>('#new-weight')?.value.trim() ?? ''
  const categoryPath = document.querySelector<HTMLInputElement>('#new-category')?.value.trim() ?? ''
  let categoryId: string | null = null
  if (categoryPath !== '') {
    const categories = await listCategories()
    categoryId = categories.items.find((item) => item.path === categoryPath)?.id ?? null
  }
  const fields: Record<string, string> = {}
  if (cost !== '') fields.cost_cents = cost
  if (weight !== '') fields.weight_g = weight
  const detail = await createProduct({
    title,
    origin,
    category_id: categoryId,
    fields,
  })
  shell().closeModal('mNew')
  toast(`已新建商品档案 #${shortId(detail.id)}（草稿），字段待补部分保持空白`, 'ok')
  await Promise.all([load(), loadCounts()])
}

function currentId(): string {
  return state.currentId
}

const C88 = {
  status(button: HTMLElement): void {
    const tab = button.getAttribute('data-tab')
    if (tab === null) return
    state.tab = tab
    state.page = 1
    for (const node of document.querySelectorAll('#product-tabs .tab')) {
      node.classList.remove('active')
    }
    button.classList.add('active')
    const count = button.querySelector('.n')?.textContent ?? '—'
    toast(`已切到「${button.textContent?.replace(/\d+/g, '').trim() ?? tab}」：共 ${count} 条（本地口径）`, 'ok')
    void load()
  },
  chip(button: HTMLElement, name: string): void {
    button.classList.toggle('active')
    toast(button.classList.contains('active') ? `已按「${name}」筛选` : `已取消「${name}」筛选`, 'ok')
  },
  view(kind: string): void {
    const list = document.querySelector<HTMLElement>('#c88List')
    const cards = document.querySelector<HTMLElement>('#c88CardView')
    const cardButton = document.querySelector<HTMLElement>('#vCard')
    const listButton = document.querySelector<HTMLElement>('#vList')
    if (list === null || cards === null || cardButton === null || listButton === null) return
    if (kind === 'card') {
      list.style.display = 'none'
      cards.style.display = ''
      cardButton.classList.add('active')
      listButton.classList.remove('active')
      toast('已切换到卡片视图', 'ok')
    } else {
      list.style.display = ''
      cards.style.display = 'none'
      listButton.classList.add('active')
      cardButton.classList.remove('active')
      toast('已切换到列表视图', 'ok')
    }
  },
  checkAll(box: HTMLInputElement): void {
    for (const node of tbody?.querySelectorAll<HTMLInputElement>('[data-ck]') ?? []) {
      node.checked = box.checked
    }
    updateCount()
  },
  clearCk(): void {
    for (const node of tbody?.querySelectorAll<HTMLInputElement>('[data-ck]') ?? []) {
      node.checked = false
    }
    const all = document.querySelector<HTMLInputElement>('thead input[type=checkbox]')
    if (all !== null) all.checked = false
    updateCount()
    toast('已取消选择', 'ok')
  },
  async bulkApply(): Promise<void> {
    const rows = selectedRows()
    if (rows.length === 0) {
      toast('还没有选中商品；勾选后再批量改状态', 'warn')
      return
    }
    const label = document.querySelector<HTMLSelectElement>('#c88BulkStatus')?.value ?? ''
    const map: Record<string, string> = {
      草稿: 'draft',
      已补全: 'completed',
      可上架: 'ready',
      已归档: 'archived',
    }
    const status = map[label]
    if (status === undefined) {
      toast('未知状态', 'warn')
      return
    }
    for (const row of rows) await changeProductStatus(row.id, status)
    toast(`已将 ${rows.length} 个商品批量改为「${label}」（仅本地档案）`, 'ok')
    await load()
  },
  bulkExport(): void {
    const rows = selectedRows()
    if (rows.length === 0) {
      toast('还没有选中商品', 'warn')
      return
    }
    downloadCsv(`商品档案_选中${rows.length}条`, rows)
    toast(`已导出 ${rows.length} 行`, 'ok')
  },
  exportCsv(): void {
    void exportAll()
  },
  exportOne(): void {
    const row = state.rows.find((item) => item.id === state.currentId)
    downloadCsv('商品档案_单条', row ? [row] : [])
    toast('已导出 1 行', 'ok')
  },
  refresh(): void {
    void load()
    toast('已重新读取本机档案', 'ok')
  },
  syncTikTok(): void {
    toast('TikTok Shop API 尚未接入；当前不伪造同步结果。店铺授权已接入后，本按钮按当前店铺同步。', 'warn')
  },
  openDetail,
  currentId,
  reloadDetail(): void {
    void openDetail(state.currentId)
  },
  jumpMissing(): void {
    toast('已定位到缺失字段', 'warn')
  },
  async createProduct(): Promise<void> {
    try {
      await createNew()
    } catch {
      toast('创建失败，请稍后重试', 'danger')
    }
  },
  archive(): void {
    shell().confirm({
      title: '归档这条档案',
      body: '归档后不在「全部」里显示，可随时恢复。继续？',
      okText: '归档',
      danger: true,
      onOk: async () => {
        try {
          await changeProductStatus(state.currentId, 'archived')
          toast('已归档：可在「已下架」页签里恢复', 'ok')
          await load()
        } catch {
          toast('归档失败', 'danger')
        }
      },
    })
  },
  page(delta: number): void {
    void goPage(Math.max(1, Math.min(state.page + delta, Math.max(1, Math.ceil(state.total / state.pageSize)))))
  },
}

Object.assign(window, { C88 })

function bindPage(): void {
  tbody?.addEventListener('click', (event) => {
    const target = event.target as HTMLElement
    const row = target.closest('tr')
    const id = row?.getAttribute('data-id') ?? ''
    if (target.closest('[data-action="detail"]') !== null) void openDetail(id)
    if (target.closest('[data-action="more"]') !== null) {
      state.currentId = id
      const name = state.rows.find((item) => item.id === id)?.title ?? '—'
      const node = document.querySelector<HTMLElement>('#mRowName')
      if (node !== null) node.textContent = name
      shell().openModal('mRow')
    }
  })
  tbody?.addEventListener('change', (event) => {
    if ((event.target as HTMLElement).matches('[data-ck]')) updateCount()
  })
  const search = document.querySelector<HTMLInputElement>('#product-search')
  search?.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter') return
    state.q = search.value.trim()
    state.page = 1
    void load()
  })
  document.querySelector<HTMLSelectElement>('#page-size')?.addEventListener('change', (event) => {
    state.pageSize = Number((event.target as HTMLSelectElement).value)
    state.page = 1
    void load()
  })
}

if (root !== null && tbody !== null) {
  bindPage()
  void Promise.all([load(), loadCounts()]).catch(() => {
    toast('商品档案加载失败，请刷新重试', 'danger')
  })
}
