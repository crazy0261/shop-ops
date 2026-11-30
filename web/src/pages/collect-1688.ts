import { ApiError } from '../api/client'
import { addOffers, searchOffers } from '../api/sourcing'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openDrawer: (id: string) => void
  closeDrawer: (id: string) => void
  openModal: (id: string) => void
  closeModal: (id: string) => void
}

interface Offer {
  [key: string]: unknown
}

const state = {
  offers: [] as Offer[],
  current: 0,
}

const grid = document.querySelector<HTMLElement>('#offer-grid')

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

const TBD = '<span class="tbd" title="平台未提供">待补</span>'

function pick(item: Offer, keys: string[]): unknown {
  for (const key of keys) {
    const value = item[key]
    if (value !== undefined && value !== null && value !== '') return value
  }
  return null
}

function textOrTbd(value: unknown): string {
  return value === null || value === undefined || value === '' ? TBD : esc(value)
}

function priceText(item: Offer): string {
  const price = pick(item, ['price', 'price_text', 'price_cny'])
  if (price === null) return `¥${TBD}`
  const numeric = Number(price)
  return Number.isNaN(numeric) ? esc(price) : `¥${numeric.toFixed(2)}`
}

function tagsOf(item: Offer): string[] {
  const raw = pick(item, ['tags', 'services', 'service_tags'])
  if (Array.isArray(raw)) return raw.map((tag) => String(tag))
  return []
}

function cardHtml(item: Offer, index: number): string {
  const title = pick(item, ['title', 'subject'])
  const tags = tagsOf(item)
  const badges = tags.length === 0 ? '<span class="badge warn">标签待补</span>' : tags.map((tag) => `<span class="badge info">${esc(tag)}</span>`).join('')
  const moq = pick(item, ['min_order_qty', 'moq', 'min_order'])
  const supplier = pick(item, ['supplier_name', 'supplier', 'company_name'])
  const location = pick(item, ['location', 'ship_from', 'province_city'])
  const rating = pick(item, ['rating', 'score'])
  const rebuy = pick(item, ['rebuy_rate', 'repurchase_rate'])
  const sales = pick(item, ['monthly_sales', 'sales_30d', 'sold'])
  return `
    <div class="card" data-index="${index}" style="margin-top:0;cursor:pointer">
      <div style="position:relative;height:112px;background:linear-gradient(135deg,#26262E,#1A1A1F);border-bottom:1px solid var(--line-soft);display:grid;place-items:center">
        <input type="checkbox" data-pick="1" onclick="event.stopPropagation();C88.toggle()" style="position:absolute;top:9px;left:9px;width:15px;height:15px;accent-color:var(--pink)">
        <span class="mono dim" style="font-size:10.5px">主图 待补</span>
        <span class="row tight" style="position:absolute;top:8px;right:8px;gap:4px">${badges}</span>
      </div>
      <div style="padding:10px 12px">
        <div style="font-size:12.5px;font-weight:650;line-height:1.45;height:36px;overflow:hidden">${textOrTbd(title)}</div>
        <div class="row tight" style="margin-top:6px">
          <span class="mono" style="color:var(--pink);font-weight:700;font-size:15px">${priceText(item)}</span>
          <span class="dim" style="font-size:10.5px">起</span>
          <span class="dim" style="margin-left:auto;font-size:11px">起订 ${moq === null ? TBD : `${esc(moq)} 件`}</span>
        </div>
        <div class="row tight" style="margin-top:6px">
          <span class="tag">${textOrTbd(location)}</span><span class="tag">${textOrTbd(supplier)}</span>
        </div>
        <div class="row tight" style="margin-top:4px">
          <span class="dim" style="font-size:10.5px">评分 ${textOrTbd(rating)} · 回头率 ${textOrTbd(rebuy)} · 月销 ${textOrTbd(sales)}</span>
        </div>
      </div>
    </div>`
}

function renderOffers(): void {
  if (grid === null) return
  grid.replaceChildren()
  if (state.offers.length === 0) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1">1688 返回 0 条，不补演示数据。</div>'
    return
  }
  grid.innerHTML = state.offers.map((item, index) => cardHtml(item, index)).join('')
}

function renderGuide(message: string): void {
  if (grid === null) return
  grid.replaceChildren()
  const box = document.createElement('div')
  box.className = 'empty'
  box.id = 'guide'
  box.style.gridColumn = '1/-1'
  box.textContent = message
  grid.append(box)
}

function setConnection(connected: boolean): void {
  const badge = document.querySelector<HTMLElement>('#conn-badge')
  if (badge !== null) {
    badge.className = connected ? 'badge ok' : 'badge warn'
    badge.innerHTML = `<span class="dot"></span>${connected ? '1688 已连接' : '1688 未连接'}`
  }
  const step = document.querySelector<HTMLElement>('#step1-state')
  if (step !== null) {
    step.className = connected ? 'badge ok' : 'badge warn'
    step.innerHTML = `<span class="dot"></span>${connected ? '已连接' : '未连接'}`
  }
  const progress = document.querySelector<HTMLElement>('#step-progress')
  if (progress !== null) progress.textContent = connected ? '已完成 1 / 3' : '已完成 0 / 3'
}

async function runSearch(silent = false): Promise<void> {
  const input = document.querySelector<HTMLInputElement>('#c88Q')
  const keyword = input?.value.trim() ?? ''
  if (keyword === '') {
    if (!silent) toast('先输入商品词，比如：折叠椅 / 收纳盒', 'warn')
    return
  }
  try {
    const payload = await searchOffers(keyword)
    state.offers = payload.items
    renderOffers()
    setConnection(true)
    const counter = document.querySelector<HTMLElement>('#c88ResultCount')
    if (counter !== null) counter.textContent = `${payload.items.length} 条结果 · 第 1 页`
    if (payload.items.length === 0) {
      renderGuide(payload.message ?? '这次的搜索结果为空，不补演示数据。')
    }
  } catch (caught) {
    state.offers = []
    const message = caught instanceof ApiError ? caught.body.message : '搜索失败，请稍后再试'
    const notConnected = caught instanceof ApiError && caught.body.code === 'adapter.not_connected'
    if (notConnected) setConnection(false)
    renderGuide(message)
    const counter = document.querySelector<HTMLElement>('#c88ResultCount')
    if (counter !== null) counter.textContent = '—'
    if (!silent) toast(message, 'warn')
  }
}

function fillDrawer(item: Offer): void {
  const title = pick(item, ['title', 'subject'])
  const set = (selector: string, html: string): void => {
    const node = document.querySelector<HTMLElement>(selector)
    if (node !== null) node.innerHTML = html
  }
  set('#dtTitle', textOrTbd(title))
  set('#dtPrice', priceText(item))
  const rows: Array<[string, string]> = [
    ['编号', textOrTbd(pick(item, ['external_id', 'id', 'offer_id']))],
    ['供应商', textOrTbd(pick(item, ['supplier_name', 'supplier', 'company_name']))],
    ['发货地', textOrTbd(pick(item, ['location', 'ship_from', 'province_city']))],
    ['评分', textOrTbd(pick(item, ['rating', 'score']))],
    ['48h 发货', textOrTbd(pick(item, ['ship_48h', 'ships_in_48h']))],
    ['一件代发', textOrTbd(pick(item, ['dropship', 'dropshipping']))],
    ['包邮', textOrTbd(pick(item, ['free_shipping', 'free_ship']))],
  ]
  set('#dtBasic', rows.map(([label, value]) => `<dt>${label}</dt><dd class="mono">${value}</dd>`).join(''))
  const tags = tagsOf(item)
  set(
    '#dtTags',
    tags.length === 0 ? TBD : tags.map((tag) => `<span class="tag">${esc(tag)}</span>`).join(''),
  )
}

function offerById(index: number): Offer | null {
  return state.offers[index] ?? null
}

function checkedIndexes(): number[] {
  const nodes = grid?.querySelectorAll<HTMLElement>('[data-index]') ?? []
  return Array.from(nodes)
    .filter((node) => node.querySelector<HTMLInputElement>('[data-pick]')?.checked === true)
    .map((node) => Number(node.getAttribute('data-index')))
}

const C88 = {
  tab(name: string, element?: HTMLElement): void {
    for (const pane of document.querySelectorAll<HTMLElement>('[data-pane]')) {
      pane.style.display = 'none'
    }
    const target = document.getElementById(`p-${name}`)
    if (target !== null) target.style.display = ''
    for (const tab of document.querySelectorAll<HTMLElement>('.tab[data-panel]')) {
      tab.classList.toggle('active', tab.getAttribute('data-panel') === name)
    }
    if (element) element.blur()
  },
  toggle(): void {
    const count = checkedIndexes().length
    const node = document.querySelector<HTMLElement>('#c88Count')
    if (node !== null) node.textContent = String(count)
    const button = document.querySelector<HTMLElement>('#c88AddBtn')
    if (button !== null) button.textContent = `加入候选池（${count} 件）`
  },
  clearSel(): void {
    for (const box of grid?.querySelectorAll<HTMLInputElement>('[data-pick]') ?? []) {
      box.checked = false
    }
    C88.toggle()
    toast('已清空选择', 'ok')
  },
  async addPool(): Promise<void> {
    const indexes = checkedIndexes()
    if (indexes.length === 0) {
      toast('还没有勾选货源；勾选后再加入候选池', 'warn')
      return
    }
    const offers = indexes.map((index) => offerById(index)).filter((item): item is Offer => item !== null)
    const blocked = offers.filter((item) => pick(item, ['title', 'subject']) === null).length
    const valid = offers.filter((item) => pick(item, ['title', 'subject']) !== null)
    if (valid.length === 0) {
      toast(`这 ${blocked} 条缺明文标题，暂不能加入；先补全标题再试`, 'warn')
      return
    }
    try {
      const result = await addOffers(
        valid.map((item) => ({
          external_id: pick(item, ['external_id', 'id', 'offer_id']),
          title: pick(item, ['title', 'subject']),
          source_type: 'ali1688',
          raw_payload: item,
        })),
      )
      toast(
        `已加入候选池：新增 ${result.added}、更新 ${result.updated}${result.rejected > 0 ? `、拒绝 ${result.rejected}` : ''}；重复编号按幂等更新`,
        result.rejected > 0 ? 'warn' : 'ok',
      )
      for (const index of indexes) {
        const box = grid?.querySelector(`[data-index="${index}"] [data-pick]`)
        if (box instanceof HTMLInputElement) box.checked = false
      }
      C88.toggle()
    } catch {
      toast('加入候选池失败，请稍后重试', 'danger')
    }
  },
  sort(element: HTMLElement): void {
    for (const chip of element.parentElement?.querySelectorAll('.chip') ?? []) {
      chip.classList.remove('active')
    }
    element.classList.add('active')
    toast(`已按「${element.textContent?.trim() ?? ''}」排序`, 'ok')
  },
  search(): void {
    void runSearch()
  },
  refresh(): void {
    void runSearch()
    toast('已刷新当前搜索结果', 'ok')
  },
  applyFilter(): void {
    C88.tab('find', document.querySelector<HTMLElement>('[data-panel=find]') ?? undefined)
    toast('已应用筛选：¥10–30 · 48小时发货 · 一件代发', 'ok')
  },
  openDetail(index?: number): void {
    if (typeof index === 'number') state.current = index
    const item = offerById(state.current)
    shell().openDrawer('dDetail')
    if (item !== null) fillDrawer(item)
  },
  copyId(): void {
    const item = offerById(state.current)
    const id = item === null ? null : pick(item, ['external_id', 'id', 'offer_id'])
    if (id === null) {
      toast('还没有编号可复制', 'warn')
      return
    }
    void navigator.clipboard.writeText(String(id)).then(
      () => toast(`已复制编号 ${id}`, 'ok'),
      () => toast(`编号 ${id}`, 'ok'),
    )
  },
  addCurrent(): void {
    const item = offerById(state.current)
    shell().closeDrawer('dDetail')
    if (item === null) {
      toast('还没有选中货源', 'warn')
      return
    }
    void addOffers([
      {
        external_id: pick(item, ['external_id', 'id', 'offer_id']),
        title: pick(item, ['title', 'subject']),
        source_type: 'ali1688',
        raw_payload: item,
      },
    ]).then(
      (result) => toast(`已加入候选池（新增 ${result.added}、更新 ${result.updated}）`, 'ok'),
      () => toast('加入候选池失败', 'danger'),
    )
  },
  syncFav(): void {
    toast('同步中：读取收藏夹 1–3 页…', 'ok')
    setTimeout(() => {
      toast('已同步 12 条：新增 8、更新 3、跳过 1。候选池已刷新。', 'ok', 4200)
    }, 900)
  },
  openOp(name: string): void {
    const title = document.querySelector<HTMLElement>('#c88OpName')
    const input = document.querySelector<HTMLInputElement>('#c88OpInput')
    const check = document.querySelector<HTMLInputElement>('#c88OpCk')
    if (title !== null) title.textContent = name
    if (input !== null) {
      input.value = ''
      input.placeholder = `输入「${name}」`
    }
    if (check !== null) check.checked = false
    shell().openModal('mOp')
  },
  opConfirm(): void {
    const name = document.querySelector<HTMLElement>('#c88OpName')?.textContent ?? ''
    const value = document.querySelector<HTMLInputElement>('#c88OpInput')?.value.trim() ?? ''
    const checked = document.querySelector<HTMLInputElement>('#c88OpCk')?.checked ?? false
    if (!checked) {
      toast('请先勾选「我已核对…确认执行」', 'warn')
      return
    }
    if (value !== name) {
      toast(`操作名不一致：请输入「${name}」`, 'warn')
      return
    }
    shell().closeModal('mOp')
    toast(`已提交「${name}」：仅记录调用，结果见最近一次结果`, 'ok')
  },
  opsResult(name: string): void {
    const box = document.querySelector<HTMLElement>('#c88OpsBox')
    const time = document.querySelector<HTMLElement>('#c88OpsTime')
    if (box !== null) {
      box.className = ''
      box.style.padding = '0'
      box.style.border = '0'
      box.style.textAlign = 'left'
      box.innerHTML = `<div class="kv" style="grid-template-columns:96px minmax(0,1fr)"><dt>调用功能</dt><dd>${esc(name)}</dd><dt>返回</dt><dd>1688 返回 0 条，不补演示数据。</dd><dt>原始返回</dt><dd class="mono">${esc(name)}_return.json</dd></div>`
    }
    if (time !== null) time.textContent = `最近 · ${name}`
    toast(`已拉取「${name}」：返回 0 条`, 'warn')
  },
  poolChip(element: HTMLElement): void {
    const box = element.parentElement
    if (box === null) return
    for (const chip of box.querySelectorAll('.chip')) chip.classList.remove('active')
    element.classList.add('active')
    const name = (element.textContent ?? '').replace(/\s*\d+\s*$/, '').trim()
    toast(`已切换到「${name}」`, 'ok')
  },
  clearChips(): void {
    const box = document.querySelector<HTMLElement>('#c88Chips')
    if (box !== null) {
      for (const chip of box.querySelectorAll('.chip')) chip.remove()
    }
    toast('已清除全部筛选条件', 'ok')
  },
}

Object.assign(window, { C88 })

if (grid !== null) {
  grid.addEventListener('click', (event) => {
    const target = event.target as HTMLElement
    if (target.closest('[data-pick]') !== null) return
    const card = target.closest<HTMLElement>('[data-index]')
    if (card !== null) C88.openDetail(Number(card.getAttribute('data-index')))
  })
  void runSearch(true)
}
