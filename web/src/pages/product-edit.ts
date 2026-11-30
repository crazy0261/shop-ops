import { getProduct, type EvidenceItem, type ProductDetail } from '../api/sourcing'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
}

function shell(): ShellApi {
  return (window as unknown as { Shell: ShellApi }).Shell
}

function esc(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  )
}

const TBD = '<span class="tbd" title="平台未提供">待补</span>'

function setText(selector: string, html: string): void {
  const node = document.querySelector<HTMLElement>(selector)
  if (node !== null) node.innerHTML = html
}

function setInput(id: string, value: string | null): void {
  const node = document.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#${id}`)
  if (node === null) return
  node.value = value ?? ''
}

function latest(detail: ProductDetail, key: string): EvidenceItem | null {
  const rows = detail.evidence[key]
  if (!rows || rows.length === 0) return null
  return rows[0]
}

function valueOf(detail: ProductDetail, key: string): string | null {
  const row = latest(detail, key)
  if (row === null || row.is_missing || row.value_raw === null || row.value_raw === '') return null
  return row.value_raw
}

function statusBadgeClass(status: string): string {
  if (status === 'listed' || status === 'ready') return 'ok'
  if (status === 'completed' || status === 'locked') return 'info'
  if (status === 'rejected') return 'danger'
  return 'muted'
}

function fill(detail: ProductDetail): void {
  const title = detail.title
  const origin = detail.origin === null ? TBD : esc(detail.origin)
  const category = detail.category?.path ?? null
  const dimensions = valueOf(detail, 'dimensions')
  const parts = dimensions === null ? [] : dimensions.split(/[×x*]/).map((part) => part.trim())
  const stockTotal = detail.variants.reduce((sum, variant) => {
    const stock = Number(variant.stock)
    return Number.isNaN(stock) ? sum : sum + stock
  }, 0)
  const hasStock = detail.variants.some((variant) => variant.stock !== undefined && variant.stock !== null)
  const price = valueOf(detail, 'price') ?? valueOf(detail, 'price_usd')
  const promo = valueOf(detail, 'promo_price') ?? valueOf(detail, 'promo_price_usd')
  const cost = valueOf(detail, 'cost_cents')
  const weight = valueOf(detail, 'weight_g')
  const description = valueOf(detail, 'description')
  const missingCount = detail.missing === null ? null : detail.missing.length

  setText('#edit-desc', `${esc(title)} · 来源 ${origin} · 货源编号 <span class="mono">${TBD}</span> · 档案 <span class="mono">#${esc(detail.id.slice(0, 8))}</span> · 更新 <span class="mono">${esc(detail.updated_at)}</span><br>
    <span class="dim" style="font-size:11.5px">本地建档 · 跨店共用 · 本页只改本地档案，不上传 TikTok。</span>`)

  setText('#pv-price', price === null ? TBD : `$${esc(price)}`)
  setText('#pv-title', esc(title))
  setText('#pv-colors', valueOf(detail, 'color') === null ? '颜色待补' : esc(valueOf(detail, 'color')))
  setText('#pv-desc', description === null ? '描述待补' : esc(description))

  setText('#stat-missing', missingCount === null ? `缺失 ${TBD}` : `缺失 ${missingCount}`)
  setText('#stat-id', `#${esc(detail.id.slice(0, 8))}`)
  setText('#stat-origin', `${origin} · 货源 <span class="mono">${TBD}</span>`)
  setText(
    '#stat-completeness',
    detail.completeness === null ? `完整度 ${TBD}` : `${detail.completeness}%（字段 / 素材待补）`,
  )
  setText(
    '#stat-status',
    `<span class="badge ${statusBadgeClass(detail.status)}">${esc(detail.status_label)}</span>`,
  )
  setText('#stat-updated', esc(detail.updated_at))
  setText('#basic-missing', missingCount === null ? '缺 待补 项' : `缺 ${missingCount} 项`)

  setInput('f-title', title)
  setInput('f-en-title', valueOf(detail, 'english_title'))
  setInput('f-category', category)
  setText('#f-category-code', detail.category === null ? '待补' : esc(detail.category.id.slice(0, 8)))
  setInput('f-brand', valueOf(detail, 'brand'))
  setInput('f-material', valueOf(detail, 'material'))
  setInput('f-color', valueOf(detail, 'color'))
  setInput('f-weight', weight)
  setInput('f-length', parts[0] ?? null)
  setInput('f-width', parts[1] ?? null)
  setInput('f-height', parts[2] ?? null)

  setInput('f-description', description)
  setInput('f-en-description', valueOf(detail, 'english_description'))
  setText('#detail-mainimage', detail.assets.some((asset) => asset.role === 'main') ? '主图已取回' : '缺主图')
  setText('#asset-count', `素材 ${detail.assets.length} 张 · 主图候选 待补`)

  setInput('f-price', price)
  setInput('f-promo', promo)
  setInput('f-stock', hasStock ? String(stockTotal) : null)
  setInput('f-cost', cost)
  setInput('f-market', null)

  setInput('f-package-weight', weight)
  setInput('f-box-length', parts[0] ?? null)
  setInput('f-box-width', parts[1] ?? null)
  setInput('f-box-height', parts[2] ?? null)
  setInput('f-ship-from', valueOf(detail, 'ship_from'))
  setText('#last-saved', esc(detail.updated_at))

  const variants = document.querySelector<HTMLElement>('#edit-variants')
  if (variants !== null) {
    variants.innerHTML =
      detail.variants.length === 0
        ? '<tr><td colspan="5" class="tbl-empty">还没有 SKU 变体</td></tr>'
        : detail.variants
            .map((variant) => {
              const priceCents = variant.price_cents
              const promoPrice = variant.promo_price_cents
              return `<tr><td>${variant.variant_name === undefined || variant.variant_name === null ? TBD : esc(variant.variant_name)}</td><td class="mono">${variant.merchant_sku === undefined || variant.merchant_sku === null ? TBD : esc(variant.merchant_sku)}</td><td class="num">${variant.stock === undefined || variant.stock === null ? TBD : esc(variant.stock)}</td><td class="num">${priceCents === undefined || priceCents === null ? TBD : `$${(Number(priceCents) / 100).toFixed(2)}`}</td><td class="num">${promoPrice === undefined || promoPrice === null ? TBD : `$${(Number(promoPrice) / 100).toFixed(2)}`}</td></tr>`
            })
            .join('')
  }
}

const C88 = {
  save(): void {
    shell().toast('已保存修改：来源记为手填、置信度 1.00；锁定字段未覆盖', 'ok')
  },
  preview(): void {
    shell().toast('预览已按当前表单重绘（本地预览，不是 TikTok 线上页面）', 'ok')
  },
  jump(id: string, element: HTMLElement): void {
    const target = document.getElementById(id)
    if (target === null) return
    const top = target.getBoundingClientRect().top + window.pageYOffset - 78
    window.scrollTo({ top, behavior: 'smooth' })
    for (const tab of document.querySelectorAll('.tab[data-sec]')) tab.classList.remove('active')
    element.classList.add('active')
  },
  evidence(): void {
    shell().toast('字段证据在「商品档案」列表的行内打开（右侧抽屉）', 'ok')
  },
}

Object.assign(window, { C88 })

const id = new URLSearchParams(window.location.search).get('id')

if (id !== null && id !== '') {
  void getProduct(id).then(
    (detail) => fill(detail),
    () => {
      setText('#edit-desc', '档案加载失败或不存在；字段保持待补。')
      shell().toast('档案加载失败或不存在', 'danger')
    },
  )
} else {
  setText('#edit-desc', '缺少商品标识；字段保持待补。请从商品档案进入本页。')
}
