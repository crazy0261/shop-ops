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
    mountLayout(root, '商品编辑').textContent = '缺少商品标识'
    return
  }
  let detail: ProductDetail
  try {
    detail = await getProduct(id)
  } catch (caught) {
    const message = caught instanceof ApiError ? caught.body.message : '加载失败'
    mountLayout(root, '商品编辑').textContent = message
    return
  }

  const container = mountLayout(root, `商品编辑 · ${detail.title}`)

  const layout = document.createElement('div')
  layout.className = 'edit-layout'

  const preview = document.createElement('aside')
  preview.className = 'preview-card'
  preview.innerHTML = `
    <h2>预览</h2>
    <dl class="kv">
      <dt>标题</dt><dd>${escapeHtml(detail.title)}</dd>
      <dt>状态</dt><dd>${escapeHtml(detail.status_label)}</dd>
      <dt>完整度</dt><dd>${escapeHtml(detail.completeness_label)}</dd>
      <dt>就绪度</dt><dd>${escapeHtml(detail.readiness_label)}</dd>
    </dl>
  `

  const sections = document.createElement('div')
  sections.id = 'edit-sections'
  sections.append(
    section('基本信息', {
      标题: detail.title,
      类目: detail.category?.path ?? null,
      来源: detail.origin,
      状态: detail.status_label,
    }),
    section('价格与成本', {
      成本: latestValue(detail, 'cost_cents'),
      币种: null,
    }),
    section('规格与重量', {
      重量: latestValue(detail, 'weight_g'),
      尺寸: latestValue(detail, 'dimensions'),
      承重: latestValue(detail, 'load_bearing_kg'),
      包装数量: latestValue(detail, 'package_qty'),
    }),
    section('素材', {
      素材数: detail.assets.length === 0 ? null : String(detail.assets.length),
      主图: latestValue(detail, 'main_image'),
    }),
    section('变体', {
      变体数: detail.variants.length === 0 ? null : String(detail.variants.length),
    }),
  )

  layout.append(preview, sections)
  container.append(layout)
}

function latestValue(detail: ProductDetail, key: string): string | null {
  const rows = detail.evidence[key]
  if (rows && rows.length > 0) {
    return rows[0].is_missing ? null : rows[0].value_raw
  }
  return null
}

function section(title: string, entries: Record<string, string | null>): HTMLElement {
  const node = document.createElement('section')
  node.className = 'section'
  const heading = document.createElement('h2')
  heading.textContent = title
  const list = document.createElement('dl')
  list.className = 'kv'
  for (const [label, value] of Object.entries(entries)) {
    const term = document.createElement('dt')
    term.textContent = label
    const description = document.createElement('dd')
    const missing = value === null || value === undefined || value === ''
    description.textContent = missing ? '待补' : value
    if (missing) {
      description.classList.add('missing')
    }
    list.append(term, description)
  }
  node.append(heading, list)
  return node
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"]/g, (char) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[char] ?? char,
  )
}

void main()
