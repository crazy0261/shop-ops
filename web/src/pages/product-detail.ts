import '../styles/b1.css'
import { ApiError } from '../api/client'
import { getProduct, type ProductDetail } from '../api/sourcing'
import { mountLayout } from '../shell/layout'

const root = document.querySelector<HTMLDivElement>('#app')
const id = new URLSearchParams(window.location.search).get('id')

async function main(): Promise<void> {
  if (root === null) {
    return
  }
  if (id === null) {
    mountLayout(root, '商品详情').textContent = '缺少商品标识'
    return
  }
  let detail: ProductDetail
  try {
    detail = await getProduct(id)
  } catch (caught) {
    const message = caught instanceof ApiError ? caught.body.message : '加载失败'
    mountLayout(root, '商品详情').textContent = message
    return
  }

  const container = mountLayout(root, detail.title)

  const grid = document.createElement('div')
  grid.className = 'panel-grid'
  grid.id = 'detail-panels'
  grid.append(
    panel(
      '基本信息',
      infoList({
        标题: detail.title,
        类目: detail.category?.path ?? '待补',
        来源: detail.origin ?? '待补',
        状态: detail.status_label,
      }),
    ),
    panel(
      '完整度与就绪度',
      infoList({
        完整度: detail.completeness_label,
        就绪度: detail.readiness_label,
        需要关注: detail.needs_attention ? '是' : '否',
      }),
    ),
    panel('字段证据', evidenceList(detail)),
    panel('素材', simpleList(detail.assets.map((asset) => String(asset.role ?? '素材')))),
    panel(
      '变体',
      simpleList(detail.variants.map((variant) => String(variant.variant_name ?? '变体'))),
    ),
    panel('缺口', simpleList(detail.gaps.map((gap) => gap.reason))),
  )
  container.append(grid)
}

function panel(title: string, body: HTMLElement): HTMLElement {
  const node = document.createElement('section')
  node.className = 'panel'
  const heading = document.createElement('h2')
  heading.textContent = title
  node.append(heading, body)
  return node
}

function infoList(entries: Record<string, string>): HTMLElement {
  const list = document.createElement('dl')
  list.className = 'kv'
  for (const [label, value] of Object.entries(entries)) {
    const term = document.createElement('dt')
    term.textContent = label
    const description = document.createElement('dd')
    description.textContent = value
    list.append(term, description)
  }
  return list
}

function evidenceList(detail: ProductDetail): HTMLElement {
  const wrap = document.createElement('div')
  const entries = Object.entries(detail.evidence)
  if (entries.length === 0) {
    wrap.textContent = '待补：没有字段级证据'
    wrap.classList.add('missing')
    return wrap
  }
  for (const [fieldKey, rows] of entries) {
    for (const row of rows) {
      const line = document.createElement('div')
      line.className = 'evidence-row'
      line.textContent = `${fieldKey} · 来源 ${row.source_type} · 取值路径 ${row.value_path ?? '待补'} · 采集时间 ${row.collected_at}`
      wrap.append(line)
    }
  }
  return wrap
}

function simpleList(items: string[]): HTMLElement {
  const wrap = document.createElement('div')
  if (items.length === 0) {
    wrap.textContent = '待补'
    wrap.classList.add('missing')
    return wrap
  }
  for (const item of items) {
    const line = document.createElement('div')
    line.className = 'evidence-row'
    line.textContent = item
    wrap.append(line)
  }
  return wrap
}

void main()
