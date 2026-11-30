import '../styles/b1.css'
import { listProducts, type ProductSummary } from '../api/sourcing'
import { mountLayout } from '../shell/layout'

const TABS = [
  { key: 'draft', label: '草稿' },
  { key: 'reviewing', label: '审核中' },
  { key: 'attention', label: '需要关注' },
  { key: 'listed', label: '在售' },
  { key: 'archived', label: '已下架' },
  { key: 'rejected', label: '已删除' },
  { key: 'all', label: '全部' },
]

const COLUMNS = ['商品', '类目', '状态', '完整度', '就绪度', '缺项', '来源', '更新时间']

const root = document.querySelector<HTMLDivElement>('#app')

if (root !== null) {
  const main = mountLayout(root, '商品档案')

  const tabs = document.createElement('div')
  tabs.className = 'tabs'
  tabs.id = 'product-tabs'
  const toolbar = document.createElement('div')
  toolbar.className = 'toolbar'
  const exportButton = document.createElement('button')
  exportButton.type = 'button'
  exportButton.className = 'btn'
  exportButton.id = 'export-csv'
  exportButton.textContent = '导出 CSV'
  toolbar.append(exportButton)

  const tableHost = document.createElement('div')
  const pagination = document.createElement('div')
  pagination.className = 'pagination'
  pagination.id = 'pagination'
  main.append(tabs, toolbar, tableHost, pagination)

  const state: { tab: string; page: number; rows: ProductSummary[]; total: number } = {
    tab: 'all',
    page: 1,
    rows: [],
    total: 0,
  }

  for (const tab of TABS) {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = `tab${tab.key === 'all' ? ' active' : ''}`
    button.dataset.tab = tab.key
    button.textContent = tab.label
    button.addEventListener('click', () => {
      state.tab = tab.key
      state.page = 1
      for (const node of tabs.querySelectorAll('.tab')) {
        node.classList.remove('active')
      }
      button.classList.add('active')
      void load()
    })
    tabs.append(button)
  }

  async function load(): Promise<void> {
    const payload = await listProducts(state.tab, state.page)
    state.rows = payload.items
    state.total = payload.total
    renderTable(tableHost, payload.items)
    pagination.replaceChildren()
    const summary = document.createElement('span')
    summary.id = 'pagination-summary'
    summary.textContent = `共 ${payload.total} 行 · 第 ${payload.page} 页 · 每页 ${payload.page_size} 条`
    const prev = document.createElement('button')
    prev.type = 'button'
    prev.className = 'btn ghost'
    prev.textContent = '上一页'
    prev.disabled = state.page <= 1
    prev.addEventListener('click', () => {
      state.page -= 1
      void load()
    })
    const next = document.createElement('button')
    next.type = 'button'
    next.className = 'btn ghost'
    next.textContent = '下一页'
    next.disabled = state.page * payload.page_size >= payload.total
    next.addEventListener('click', () => {
      state.page += 1
      void load()
    })
    pagination.append(summary, prev, next)
  }

  exportButton.addEventListener('click', () => {
    void exportCsv(state.tab)
  })

  void load()
}

function cell(text: string, missing = false): HTMLTableCellElement {
  const element = document.createElement('td')
  element.textContent = text
  if (missing) {
    element.classList.add('missing')
  }
  return element
}

function renderTable(host: HTMLElement, rows: ProductSummary[]): void {
  host.replaceChildren()
  const wrap = document.createElement('div')
  wrap.className = 'table-wrap'
  const table = document.createElement('table')
  table.id = 'product-table'
  const thead = document.createElement('thead')
  const headRow = document.createElement('tr')
  for (const column of COLUMNS) {
    const th = document.createElement('th')
    th.textContent = column
    headRow.append(th)
  }
  thead.append(headRow)

  const tbody = document.createElement('tbody')
  for (const row of rows) {
    const tr = document.createElement('tr')
    tr.dataset.id = row.id
    tr.addEventListener('click', () => {
      window.location.assign(`/product-detail.html?id=${row.id}`)
    })
    const category = row.category?.path ?? '待补'
    const missing = row.missing === null ? '待补' : String(row.missing.length)
    tr.append(
      cell(row.title),
      cell(category, row.category === null),
      cell(row.status_label),
      cell(row.completeness_label, row.completeness === null),
      cell(row.readiness_label, row.readiness === 'unknown'),
      cell(missing, row.missing === null),
      cell(row.origin ?? '待补', row.origin === null),
      cell(new Date(row.updated_at).toLocaleString('zh-CN')),
    )
    tbody.append(tr)
  }
  table.append(thead, tbody)
  wrap.append(table)
  host.append(wrap)
}

async function exportCsv(tab: string): Promise<void> {
  const rows: ProductSummary[] = []
  let page = 1
  let total = Number.POSITIVE_INFINITY
  while (rows.length < total) {
    const payload = await listProducts(tab, page, 100)
    total = payload.total
    rows.push(...payload.items)
    if (payload.items.length === 0) {
      break
    }
    page += 1
  }
  const header = ['商品', '类目', '状态', '完整度', '就绪度', '缺项', '来源', '更新时间']
  const lines = [header.join(',')]
  for (const row of rows) {
    lines.push(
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
  const blob = new Blob([`﻿${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' })
  const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14)
  const anchor = document.createElement('a')
  anchor.href = URL.createObjectURL(blob)
  anchor.download = `商品档案_默认工作区_${stamp}.csv`
  anchor.click()
  URL.revokeObjectURL(anchor.href)

  const notice = document.createElement('span')
  notice.id = 'export-notice'
  notice.textContent = `已导出 ${rows.length} 行`
  document.querySelector('#pagination')?.append(notice)
}
