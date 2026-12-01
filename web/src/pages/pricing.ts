import { ApiError, request } from '../api/client'

interface Decision {
  product_id: string
  product_title: string | null
  margin_score: string | null
  compete_score: string | null
  content_score: string | null
  total_score: string | null
  verdict: 'worth' | 'watch' | 'pass' | null
  hard_gate_hit: boolean
  capped_reason: string | null
  detail: {
    costs?: Record<string, string | null>
    dimensions?: Record<string, string | null>
    weights?: Record<string, string>
    market_price?: string | null
    billable_weight?: string | null
    weight_basis?: string | null
    error?: string
  }
}

interface RunPayload {
  run: {
    id: string
    fingerprint: string
    weights: Record<string, string>
    product_count: number
    missing_count: number
    has_demo: boolean
    created_at: string
  }
  items: Decision[]
  total: number
}

interface MarketInput {
  market_price: string | null
  category_fee_rate: string | null
  same_sku_supply: number | null
  price_band: string | null
  review_barrier: string | null
  visual_score: string | null
  scene_count: number | null
  pain_keywords: string[]
  source: Record<string, unknown>
}

const RUN_KEY = 'shopops.pricing.run'
const STATUS: Record<string, { cls: string; label: string }> = {
  worth: { cls: 'ok', label: '值得做' },
  watch: { cls: 'warn', label: '观察' },
  pass: { cls: 'muted', label: '不做' },
}

const state = {
  run: null as RunPayload['run'] | null,
  items: [] as Decision[],
  filter: 'all',
  current: null as Decision | null,
}

const tbody = document.querySelector<HTMLElement>('#pfTable tbody')

function esc(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  )
}

const TBD = '<span class="tbd" title="平台未提供">待补</span>'

function money(value: string | null | undefined): string {
  if (value === null || value === undefined) return TBD
  const numeric = Number(value)
  return Number.isNaN(numeric) ? esc(value) : `$${numeric.toFixed(2)}`
}

function percent(value: string | null | undefined): string {
  if (value === null || value === undefined) return TBD
  const numeric = Number(value)
  return Number.isNaN(numeric) ? esc(value) : `${(numeric * 100).toFixed(1)}%`
}

function toast(message: string, kind = 'ok'): void {
  ;(window as unknown as { Shell: { toast: (m: string, k?: string) => void } }).Shell.toast(message, kind)
}

function verdictBadge(item: Decision): string {
  const status = item.verdict === null ? null : STATUS[item.verdict]
  if (status === null) return '<span class="badge muted">未评分</span>'
  return `<span class="badge ${status.cls}"><span class="dot"></span>${status.label}</span>`
}

function qualityTag(item: Decision): string {
  if (item.total_score === null) return '<span class="tag">不出分</span>'
  if (item.capped_reason !== null) return '<span class="tag">封顶</span>'
  if (state.run?.has_demo) return '<span class="tag">演示源</span>'
  return '<span class="tag">数据齐</span>'
}

function rowHtml(item: Decision, index: number): string {
  const costs = item.detail.costs ?? {}
  const filter = item.total_score === null ? 'none' : (item.verdict ?? 'none')
  const score = item.total_score === null ? 0 : Number(item.total_score)
  return `
    <tr data-v="${filter}" data-score="${score}" data-missing="${item.total_score === null ? 1 : 0}"
        data-name="${esc(item.product_title ?? item.product_id)}">
      <td class="mono">${String(index + 1).padStart(2, '0')}</td>
      <td>
        <div style="font-weight:650">${esc(item.product_title ?? '标题待补')}</div>
        <div class="dim" style="font-size:11px">#${esc(item.product_id.slice(0, 8))}</div>
        ${qualityTag(item)}
      </td>
      <td><div>${TBD}</div><div class="dim" style="font-size:11px">不并入总分</div></td>
      <td class="num">${percent(costs.gross_margin)}</td>
      <td class="num">${money(costs.breakeven)}</td>
      <td class="num">${money(item.detail.market_price)}</td>
      <td class="num" style="font-weight:700">${item.total_score === null ? '<span class="badge muted">不出分</span>' : esc(item.total_score)}</td>
      <td>${verdictBadge(item)}${item.capped_reason ? `<div class="dim" style="font-size:10.5px;margin-top:3px">${esc(item.capped_reason)}</div>` : ''}</td>
      <td><button class="btn sm ghost" data-card="${esc(item.product_id)}">选品卡</button></td>
    </tr>`
}

function render(): void {
  if (tbody === null) return
  const filtered = state.items.filter((item) => {
    const filter = item.total_score === null ? 'none' : (item.verdict ?? 'none')
    if (state.filter !== 'all' && filter !== state.filter) return false
    const keyword = (document.querySelector<HTMLInputElement>('#pfSearch')?.value ?? '').trim().toLowerCase()
    if (keyword && !(item.product_title ?? '').toLowerCase().includes(keyword)) return false
    const min = Number(document.querySelector<HTMLSelectElement>('#pfScore')?.value ?? '0') || 0
    if (min && Number(item.total_score ?? 0) < min) return false
    if (document.querySelector<HTMLInputElement>('#pfMiss')?.checked && item.total_score !== null) return false
    return true
  })
  tbody.innerHTML =
    filtered.map(rowHtml).join('') +
    '<tr id="pfEmpty" style="display:none"><td colspan="9" class="tbl-empty">没有符合条件的商品。放宽总分下限，或取消「只看缺数据」。</td></tr>'
  const shown = document.querySelector<HTMLElement>('#shownCount')
  if (shown !== null) shown.textContent = String(filtered.length)
  const empty = document.querySelector<HTMLElement>('#pfEmpty')
  if (empty !== null && filtered.length === 0) empty.style.display = ''
}

function kpis(): void {
  const set = (id: string, html: string): void => {
    const node = document.getElementById(id)
    if (node !== null) node.innerHTML = html
  }
  if (state.run === null) {
    set('kpiProducts', '—')
    set('kpiProductsSub', '尚未评分')
    set('kpiScored', '—')
    set('kpiScoredSub', '—')
    set('kpiWorth', '—')
    set('kpiWatch', '—')
    set('kpiPass', '—')
    return
  }
  const worth = state.items.filter((item) => item.verdict === 'worth').length
  const watch = state.items.filter((item) => item.verdict === 'watch').length
  const pass = state.items.filter((item) => item.verdict === 'pass').length
  const none = state.items.filter((item) => item.total_score === null).length
  const capped = state.items.filter((item) => item.capped_reason !== null).length
  const scored = state.items.filter((item) => item.total_score !== null).length
  const chip = (key: string, value: number): void => {
    const node = document.querySelector<HTMLElement>(`#pfChips .chip[data-v="${key}"] .n`)
    if (node !== null) node.textContent = String(value)
  }
  chip('all', state.run.product_count)
  chip('worth', worth)
  chip('watch', watch)
  chip('pass', pass)
  chip('none', none)
  set('shownTotal', String(state.run.product_count))
  set('badgeMissing', `${state.run.missing_count} 条不出分`)
  set('badgeCapped', `${capped} 条封顶`)
  set('badgeDemo', state.run.has_demo ? '含演示源' : '无演示源')
  set(
    'qualityText',
    `本批 ${state.run.product_count} 条中 ${state.run.missing_count} 条不出分、${capped} 条封顶；${state.run.has_demo ? '含演示数据，不参与「值得做」结论。' : '不含演示数据。'}`,
  )
  set('kpiProducts', `${state.run.product_count}<small>件</small>`)
  set('kpiProductsSub', `真实 ${state.run.product_count} · 演示 ${state.run.has_demo ? '有' : '无'}`)
  set('kpiScored', `${scored}<small>件</small>`)
  set('kpiScoredSub', `缺采购价 ${state.run.missing_count}`)
  set('kpiWorth', `${worth}<small>件</small>`)
  set('kpiWatch', `${watch}<small>件</small>`)
  set('kpiPass', `${pass}<small>件</small>`)
  set('batchNo', esc(`W5-${state.run.id.slice(0, 8)}`))
  const status = document.getElementById('batchStatus')
  if (status !== null) status.className = 'badge ok'
  if (status !== null) status.textContent = '已完成'
  set(
    'batchMeta',
    `指纹 ${esc(state.run.fingerprint.slice(0, 12))} · ${esc(new Date(state.run.created_at).toLocaleString('zh-CN'))}`,
  )
}

async function loadRun(id: string): Promise<void> {
  const payload = await request<RunPayload>(`/api/v1/pricing/runs/${id}`)
  state.run = payload.run
  state.items = payload.items
  kpis()
  render()
}

function emptyState(): void {
  state.run = null
  state.items = []
  kpis()
  if (tbody !== null) {
    tbody.innerHTML =
      '<tr><td colspan="9" class="tbl-empty">尚未评分。点击「重新生成排名」按当前成本与市场输入跑一批。</td></tr>'
  }
}

async function regenerate(): Promise<void> {
  try {
    const result = await request<{ run_id: string; reused: boolean }>('/api/v1/pricing/runs', {
      method: 'POST',
      body: JSON.stringify({}),
    })
    localStorage.setItem(RUN_KEY, result.run_id)
    await loadRun(result.run_id)
    toast(result.reused ? '已载入同指纹批次' : '已生成新批次', 'ok')
  } catch (caught) {
    const message = caught instanceof ApiError ? caught.body.message : '生成失败'
    toast(message, 'warn')
  }
}

function openCard(productId: string): void {
  const item = state.items.find((row) => row.product_id === productId)
  if (item === undefined) return
  state.current = item
  const shell = (window as unknown as { Shell: { openDrawer: (id: string) => void } }).Shell
  shell.openDrawer('pricingCard')
  const status = item.verdict === null ? null : STATUS[item.verdict]
  const badge = document.getElementById('pcVerdict')
  if (badge !== null) {
    badge.className = `badge ${status?.cls ?? 'muted'}`
    badge.textContent = status?.label ?? '未评分'
  }
  const idNode = document.getElementById('pcId')
  if (idNode !== null) idNode.textContent = item.product_id.slice(0, 8)
  const note = document.getElementById('pcDisclaimer')
  if (note !== null) {
    note.textContent = state.run?.has_demo
      ? '演示数据，不构成真实选品结论'
      : '数据来自本机批次，不构成真实选品结论'
  }
  const body = document.getElementById('pcBody')
  if (body === null) return
  const costs = item.detail.costs ?? {}
  const labels: Array<[string, string, string]> = [
    ['采购价', 'purchase', '成本卡'],
    ['头程物流', 'first_leg', '成本卡'],
    ['尾程物流', 'last_leg', '成本卡'],
    ['平台佣金', 'commission', '按费率'],
    ['广告', 'ads', '市场价 15%'],
    ['退货损耗', 'return_loss', '市场价 8%'],
  ]
  const dims: Array<[string, string, number]> = [
    ['毛利', 'margin', 45],
    ['竞争', 'compete', 30],
    ['内容', 'content', 25],
  ]
  body.innerHTML = `
    <div class="row" style="justify-content:space-between;align-items:flex-start;margin-bottom:14px">
      <div><div class="eyebrow">SOURCE SCORING CARD</div>
        <div style="font-size:17px;font-weight:700;margin-top:5px">${esc(item.product_title ?? '标题待补')}</div>
        <div class="dim" style="font-size:12px;margin-top:4px">#${esc(item.product_id.slice(0, 8))} · ${esc(item.capped_reason ?? '')}</div>
      </div>
      <div class="row tight"><span class="badge ${status?.cls ?? 'muted'}">${status?.label ?? '未评分'}</span>
        <span class="badge">总分 <b class="mono" style="margin-left:3px">${item.total_score ?? '不出分'}</b></span>
        <span class="tag">${item.total_score === null ? '不出分' : '数据齐'}</span></div>
    </div>
    <div class="card" style="margin-top:0"><div class="card-hd"><div class="card-title">六项成本<span class="sub">金额单位 USD · 单件口径</span></div>
      <span class="badge muted" style="margin-left:auto">共 6 项</span></div>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th>成本项</th><th class="num">金额</th><th>来源</th><th>状态</th></tr></thead><tbody>
      ${labels.map(([label, key, source]) => `<tr><td>${label}</td><td class="num">${money(costs[key])}</td><td class="muted" style="font-size:11.5px">${source}</td><td><span class="badge ${costs[key] === null || costs[key] === undefined ? 'warn' : 'ok'}">${costs[key] === null || costs[key] === undefined ? '待补' : '已录'}</span></td></tr>`).join('')}
      </tbody></table></div></div>
    <div class="grid g3" style="gap:10px;margin-top:12px">
      ${[
        ['保本价', money(costs.breakeven)],
        ['市场价', money(item.detail.market_price)],
        ['单件毛利', money(costs.unit_profit)],
        ['毛利率', percent(costs.gross_margin)],
        ['安全垫', costs.safety === null || costs.safety === undefined ? TBD : `${Number(costs.safety).toFixed(2)}×`],
        ['计费重', item.detail.billable_weight === null || item.detail.billable_weight === undefined ? TBD : `${esc(item.detail.billable_weight)} kg`],
      ].map(([label, value]) => `<div class="stat" style="padding:10px 12px"><div class="stat-k">${label}</div><div class="stat-v" style="font-size:17px;margin-top:4px">${value}</div></div>`).join('')}
    </div>
    <div class="hr"></div>
    <div class="row" style="justify-content:space-between;margin-bottom:9px"><div class="card-title">三维分数<span class="sub">毛利 45 / 竞争 30 / 内容 25</span></div>
      <span class="mono dim" style="font-size:11px">加权合计 ${item.total_score ?? '不出分'}</span></div>
    ${dims.map(([label, key, max]) => {
      const value = item.detail.dimensions?.[key] ?? null
      const pct = value === null ? 0 : Math.round((Number(value) / max) * 100)
      const color = pct >= 75 ? 'var(--ok)' : pct >= 55 ? 'var(--warn)' : 'var(--danger)'
      return `<div style="margin-bottom:10px"><div class="row" style="justify-content:space-between;font-size:12px"><span class="muted">${label} <span class="dim">· 权重 ${max}</span></span><span class="mono">${value === null ? '<span class="tbd">不出分</span>' : `${esc(value)} / ${max}`}</span></div><div style="height:6px;background:var(--panel-3);border-radius:3px;overflow:hidden;margin-top:5px"><div style="width:${pct}%;height:100%;background:${color}"></div></div></div>`
    }).join('')}
    <div class="hr"></div>
    <div class="card" style="margin-top:0;background:var(--bg)"><div class="card-hd"><div class="card-title">供应商五项<span class="sub">独立栏</span></div><span class="badge muted" style="margin-left:auto">不并入总分</span></div><div class="card-bd"><div class="kv" style="grid-template-columns:88px minmax(0,1fr)"><dt>供应商</dt><dd>${TBD}</dd></div><div class="hint" style="margin-top:9px">只用于挑供应商，不参与选品总分。</div></div></div>
    <div class="hr"></div>
    <div class="row" style="justify-content:space-between;margin-bottom:8px"><div class="card-title">市场输入</div><span class="badge muted">人工 / 接口可追</span></div>
    <div id="pcMarket" class="kv" style="grid-template-columns:88px minmax(0,1fr)"><dt>市场价</dt><dd class="mono">${money(item.detail.market_price)}</dd><dt>来源</dt><dd>${TBD}</dd></div>
  `
  void loadMarket(item.product_id)
  const go = document.getElementById('pcGo')
  if (go instanceof HTMLAnchorElement) go.href = `listing.html?product=${item.product_id}`
}

async function loadMarket(productId: string): Promise<void> {
  try {
    const payload = await request<{ market_input: MarketInput | null }>(
      `/api/v1/pricing/market-inputs/${productId}`,
    )
    const node = document.getElementById('pcMarket')
    if (node === null) return
    const market = payload.market_input
    if (market === null) {
      node.innerHTML = '<dt>市场价</dt><dd>未录入市场数据</dd>'
      return
    }
    const source = Object.keys(market.source).length > 0 ? Object.keys(market.source).join(' / ') : '人工'
    node.innerHTML = `<dt>市场价</dt><dd class="mono">${money(market.market_price)}</dd><dt>来源</dt><dd>${esc(source)}</dd><dt>类目费率</dt><dd class="mono">${market.category_fee_rate ?? TBD}</dd><dt>场景数</dt><dd>${market.scene_count ?? TBD}</dd>`
  } catch {
    /* 市场输入读取失败时保留初始占位 */
  }
}

function exportCsv(): void {
  const header = ['#', '商品', '供应商', '毛利率', '保本', '市场', '总分', '判定', '数据质量']
  const lines = [header.join(',')]
  state.items.forEach((item, index) => {
    lines.push(
      [
        index + 1,
        item.product_title ?? '待补',
        '待补',
        percent(item.detail.costs?.gross_margin ?? null).replace(/<[^>]+>/g, ''),
        money(item.detail.costs?.breakeven ?? null).replace(/<[^>]+>/g, ''),
        money(item.detail.market_price ?? null).replace(/<[^>]+>/g, ''),
        item.total_score ?? '不出分',
        item.verdict === null ? '不出分' : (STATUS[item.verdict]?.label ?? item.verdict),
        item.capped_reason ?? '数据齐',
      ]
        .map((value) => `"${String(value).replaceAll('"', '""')}"`)
        .join(','),
    )
  })
  const stamp = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 14)
  const blob = new Blob([`﻿${lines.join('\n')}`], { type: 'text/csv;charset=utf-8' })
  const anchor = document.createElement('a')
  anchor.href = URL.createObjectURL(blob)
  anchor.download = `W5v2_选品排名_默认_${stamp}.csv`
  anchor.click()
  URL.revokeObjectURL(anchor.href)
  toast(`已导出 ${state.items.length} 行`, 'ok')
}

declare global {
  interface Window {
    setV: (el: HTMLElement, v: string) => void
    applyFilters: () => void
    resetFilters: () => void
    openCard: (id: string) => void
  }
}

window.setV = (el, v) => {
  state.filter = v
  for (const chip of document.querySelectorAll('#pfChips .chip')) chip.classList.remove('active')
  el.classList.add('active')
  render()
}
window.applyFilters = render
window.resetFilters = () => {
  state.filter = 'all'
  for (const chip of document.querySelectorAll('#pfChips .chip')) chip.classList.remove('active')
  document.querySelector('#pfChips .chip[data-v="all"]')?.classList.add('active')
  const search = document.querySelector<HTMLInputElement>('#pfSearch')
  if (search !== null) search.value = ''
  const score = document.querySelector<HTMLSelectElement>('#pfScore')
  if (score !== null) score.value = '0'
  const miss = document.querySelector<HTMLInputElement>('#pfMiss')
  if (miss !== null) miss.checked = false
  render()
  toast('筛选已重置', 'ok')
}
window.openCard = openCard

document.getElementById('regenBtn')?.addEventListener('click', () => void regenerate())
document.getElementById('exportBtn')?.addEventListener('click', exportCsv)
tbody?.addEventListener('click', (event) => {
  const target = (event.target as HTMLElement).closest<HTMLElement>('[data-card]')
  if (target !== null) openCard(target.getAttribute('data-card') ?? '')
})
document.querySelector('#pfSearch')?.addEventListener('input', render)
document.querySelector('#pfScore')?.addEventListener('change', render)
document.querySelector('#pfMiss')?.addEventListener('change', render)

const saved = localStorage.getItem(RUN_KEY)
if (saved !== null) {
  void loadRun(saved).catch(() => emptyState())
} else {
  emptyState()
}
