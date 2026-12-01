import { ApiError, currentSession, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
}

interface StoreInfo {
  id: string
  alias: string
  name: string
  country: string
}

interface ProductItem {
  id: string
  title: string
}

interface CostCard {
  id: string
  product_id: string
  effective_date: string
  purchase: string | null
  first_leg: string | null
  packing: string | null
  landed_cost: string | null
  usable: boolean
  source: string
}

interface PnlRow {
  line_id: string
  settlement_no: string
  product_id: string | null
  occurred_on: string
  currency: string
  gross: string | null
  fee: string | null
  refund: string | null
  net: string | null
  landed_cost: string | null
  fx_rate: string | null
  fx_date: string | null
  fx_source: string | null
  net_cny: string | null
  landed_cny: string | null
  gross_profit_cny: string | null
  cost_card_source: string | null
  complete: boolean
}

interface Pnl {
  period: string
  rows: PnlRow[]
  totals: Record<string, string | null>
  complete: boolean
  gaps: Array<{ kind: string; detail: string }>
  formula: string
}

interface FxRate {
  id: string
  base_currency: string
  quote_currency: string
  rate_date: string
  rate: string
  source: string
}

interface RunSummary {
  run_id: string
  period: string
  total_count: number
  matched_count: number
  diff_counts: Record<string, number>
  created_at: string
}

interface RunDetail extends RunSummary {
  details: Array<{
    line_id: string
    settlement_no: string
    occurred_on: string
    currency: string
    line_net: string | null
    fee: string | null
    status: string
    entry_id: string | null
    amount_diff: string | null
    date_diff: number | null
  }>
}

const STATUS_LABEL: Record<string, string> = {
  matched: '匹配',
  fee_diff: '手续费差',
  no_entry: '无入账',
  amount_mismatch: '金额不一致',
  date_diff: '日期差 >1 天',
}
const STATUS_CLS: Record<string, string> = {
  matched: 'ok',
  fee_diff: 'warn',
  no_entry: 'danger',
  amount_mismatch: 'danger',
  date_diff: 'warn',
}
const REASON: Record<string, string> = {
  fee_diff: '差额等于手续费，平台费率与入账口径不一致',
  no_entry: '结算单有行、账上没有对应流水',
  amount_mismatch: '金额不一致且差额不是手续费',
  date_diff: '金额一致但日期差超过 1 天',
}
const FIX: Record<string, string> = {
  fee_diff: '按入账金额记账，差额进平台费',
  no_entry: '补录流水，或确认是否漏记',
  amount_mismatch: '追平台账单，禁止改本地金额掩盖',
  date_diff: '确认跨期入账，不直接判不匹配',
}

const state = {
  store: null as StoreInfo | null,
  period: '',
  products: [] as ProductItem[],
  pnl: null as Pnl | null,
  cards: [] as CostCard[],
  fx: [] as FxRate[],
  latestRun: null as RunDetail | null,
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

function moneyText(value: string | null, unit = '¥'): string {
  if (value === null || value === '') return '数据缺失'
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return esc(value)
  return `${unit}${numeric.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function currentPeriod(): string {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
}

function productTitle(productId: string | null): string {
  if (!productId) return '未挂商品'
  return state.products.find((item) => item.id === productId)?.title ?? productId.slice(0, 8)
}

async function load(): Promise<void> {
  const input = byId<HTMLInputElement>('pnlPeriod')
  if (input && !input.value) input.value = currentPeriod()
  state.period = input?.value || currentPeriod()
  try {
    const session = await currentSession()
    state.store = session.store
  } catch {
    state.store = null
  }
  setText('finStore', state.store ? `${state.store.alias} · ${state.store.country}` : '未选择店铺')
  if (!state.store) {
    toast('先选店铺：资金台账按店隔离，不做跨店合并', 'warn', 4200)
    return
  }
  try {
    const products = await request<{ items: ProductItem[] }>('/api/v1/products?page_size=50')
    state.products = products.items
  } catch {
    state.products = []
  }
  const select = byId<HTMLSelectElement>('ccProduct')
  if (select) {
    select.innerHTML =
      state.products.length === 0
        ? '<option value="">先建商品档案</option>'
        : state.products.map((item) => `<option value="${item.id}">${esc(item.title)}</option>`).join('')
  }
  await Promise.all([reloadPnl(), reloadCards(), reloadFx(), reloadRuns()])
}

async function reloadPnl(): Promise<void> {
  if (!state.store) return
  const input = byId<HTMLInputElement>('pnlPeriod')
  state.period = input?.value || state.period || currentPeriod()
  try {
    state.pnl = await request<Pnl>(
      `/api/v1/finance/pnl?store_id=${state.store.id}&period=${state.period}`,
    )
    renderPnl()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function renderPnl(): void {
  const pnl = state.pnl
  if (!pnl) return
  const totals = pnl.totals
  setText('pnlRevenue', moneyText(totals.revenue_cny))
  setText('pnlLanded', moneyText(totals.landed_cny))
  const fee = totals.fee_cny
  const refund = totals.refund_cny
  const ads = totals.ads_cny
  const fees =
    fee === null || refund === null || ads === null
      ? null
      : (Number(fee) + Number(refund) + Number(ads)).toFixed(2)
  setText('pnlFees', moneyText(fees))
  const profit = byId('pnlProfit')
  if (profit) {
    if (!pnl.complete || totals.profit_cny === null) {
      profit.textContent = '不完整'
      profit.style.color = '#FF8C9B'
    } else {
      profit.textContent = moneyText(totals.profit_cny)
      profit.style.color = '#79E3A9'
    }
  }
  setText('pnlFormula', pnl.formula)

  const rows = byId('pnlRows')
  if (rows) {
    rows.innerHTML =
      pnl.rows.length === 0
        ? '<tr><td colspan="8" class="tbl-empty">还没有结算单；收入/成本都标数据缺失，不给 0</td></tr>'
        : pnl.rows
            .map(
              (row) => `<tr data-line="${esc(row.line_id)}">
                <td>结算收入</td>
                <td class="mono">${esc(row.settlement_no)}<div class="dim" style="font-size:10.5px">${esc(row.line_id)} · 批次 ${esc(row.cost_card_source ?? '数据缺失')} · 落地 ${esc(row.landed_cost ?? '数据缺失')}</div></td>
                <td class="mono">${esc(row.occurred_on.slice(5))}</td>
                <td class="num">${esc(row.net ?? '数据缺失')} ${esc(row.currency)}</td>
                <td class="num">${esc(row.fee ?? '待补')}</td>
                <td class="num">${esc(row.fx_rate ?? '缺失')}</td>
                <td class="num">${row.net_cny === null ? '<span class="tbd">数据缺失</span>' : esc(row.net_cny)}</td>
                <td><button class="linkbtn" data-trace="${esc(row.line_id)}">原始行</button></td>
              </tr>`,
            )
            .join('')
  }
  const gaps = byId('pnlGaps')
  if (gaps) {
    if (pnl.gaps.length === 0) {
      gaps.style.display = 'none'
    } else {
      gaps.style.display = ''
      gaps.innerHTML = `<b>数据缺口（不估算）：</b>${pnl.gaps
        .map((gap) => `${esc(gap.kind)} · ${esc(gap.detail)}`)
        .join('；')}。这些项不含在利润里。`
    }
  }
}

async function reloadCards(): Promise<void> {
  if (!state.store) return
  try {
    const data = await request<{ items: CostCard[] }>(
      `/api/v1/finance/cost-cards?store_id=${state.store.id}`,
    )
    state.cards = data.items
    const rows = byId('ccRows')
    if (!rows) return
    rows.innerHTML =
      data.items.length === 0
        ? '<tr><td colspan="7" class="tbl-empty">还没有成本卡</td></tr>'
        : data.items
            .map(
              (card) => `<tr>
                <td>${esc(productTitle(card.product_id))}</td>
                <td class="mono">${esc(card.source)}</td>
                <td class="mono">${esc(card.effective_date.slice(5))}</td>
                <td class="num">${esc(card.purchase ?? '待补')}</td>
                <td class="num">${esc(card.first_leg ?? '待补')}</td>
                <td class="num">${esc(card.packing ?? '待补')}</td>
                <td class="num">${card.usable ? esc(card.landed_cost) : '<span class="tbd">数据缺失</span>'}</td>
              </tr>`,
            )
            .join('')
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function saveCostCard(): Promise<void> {
  if (!state.store) return
  const product = byId<HTMLSelectElement>('ccProduct')?.value ?? ''
  const source = byId<HTMLInputElement>('ccBatch')?.value.trim() ?? ''
  const effective = byId<HTMLInputElement>('ccDate')?.value ?? ''
  if (!product || !source || !effective) {
    toast('商品、批次号、生效日期都必填', 'danger')
    return
  }
  try {
    const result = await request<{ created: boolean; card: CostCard }>(
      `/api/v1/finance/cost-cards/${product}`,
      {
        method: 'PUT',
        body: JSON.stringify({
          store_id: state.store.id,
          effective_date: effective,
          purchase: byId<HTMLInputElement>('ccPurchase')?.value.trim() || null,
          first_leg: byId<HTMLInputElement>('ccFirst')?.value.trim() || null,
          packing: byId<HTMLInputElement>('ccPacking')?.value.trim() || null,
          source,
        }),
      },
    )
    toast(
      `成本卡 ${source} 已${result.created ? '保存' : '更新'}，落地成本 ${result.card.landed_cost ?? '数据缺失'}`,
      result.card.landed_cost ? 'ok' : 'warn',
      4200,
    )
    await reloadCards()
    await reloadPnl()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function reloadFx(): Promise<void> {
  try {
    const data = await request<{ items: FxRate[] }>('/api/v1/finance/fx-rates')
    state.fx = data.items
    const rows = byId('fxRows')
    if (!rows) return
    rows.innerHTML =
      data.items.length === 0
        ? '<tr><td colspan="4" class="tbl-empty">还没有汇率</td></tr>'
        : data.items
            .map(
              (rate) => `<tr>
                <td>${esc(rate.base_currency)}→${esc(rate.quote_currency)}</td>
                <td class="mono">${esc(rate.rate_date.slice(5))}</td>
                <td class="num">${esc(rate.rate)}</td>
                <td>${esc(rate.source)}</td>
              </tr>`,
            )
            .join('')
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function saveFx(): Promise<void> {
  const day = byId<HTMLInputElement>('fxDate')?.value ?? ''
  const rate = byId<HTMLInputElement>('fxRate')?.value.trim() ?? ''
  if (!day || !rate) {
    toast('日期和汇率都必填', 'danger')
    return
  }
  try {
    await request(`/api/v1/finance/fx-rates/${day}`, {
      method: 'PUT',
      body: JSON.stringify({
        base_currency: 'USD',
        quote_currency: 'CNY',
        rate,
        source: 'manual',
      }),
    })
    toast(`汇率 ${day} 已保存：${rate}`, 'ok')
    await reloadFx()
    await reloadPnl()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function reloadRuns(): Promise<void> {
  if (!state.store) return
  try {
    const data = await request<{ items: RunSummary[] }>(
      `/api/v1/finance/reconcile?store_id=${state.store.id}`,
    )
    if (data.items.length === 0) {
      state.latestRun = null
      setText('statReconcile', '—')
      setText('statReconcileSub', '还没有对账')
      return
    }
    const newest = data.items[0]
    const detail = await request<RunDetail>(
      `/api/v1/finance/reconcile/${newest.run_id}?store_id=${state.store.id}`,
    )
    state.latestRun = detail
    renderRun(detail)
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function runReconcile(): Promise<void> {
  if (!state.store) return
  try {
    const result = await request<RunDetail>('/api/v1/finance/reconcile', {
      method: 'POST',
      body: JSON.stringify({ store_id: state.store.id, period: state.period }),
    })
    state.latestRun = result
    renderRun(result)
    toast(
      `对账完成：匹配 ${result.matched_count}/${result.total_count} 笔，差异 ${
        result.total_count - result.matched_count
      } 条`,
      'ok',
      4200,
    )
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function renderRun(run: RunDetail): void {
  const rate = run.total_count === 0 ? null : (run.matched_count / run.total_count) * 100
  const stat = byId('statReconcile')
  if (stat) stat.innerHTML = `${run.matched_count}/${run.total_count}<small>笔</small>`
  setText('statReconcileSub', `差异 ${run.total_count - run.matched_count} 条 · ${run.period}`)
  const summary = byId('reconSummary')
  if (summary) {
    const cls = rate === null ? 'muted' : rate >= 95 ? 'ok' : 'danger'
    summary.innerHTML = `<span class="badge ${cls}">匹配率 ${
      rate === null ? '—' : `${rate.toFixed(1)}%（阈值 95%）`
    }</span><span class="dim">匹配 ${run.matched_count}/${run.total_count} 笔；差异 ${
      run.total_count - run.matched_count
    } 条。</span>`
  }
  const diffRows = byId('reconDiffRows')
  if (diffRows) {
    const diffs = run.details.filter((item) => item.status !== 'matched')
    diffRows.innerHTML =
      diffs.length === 0
        ? '<tr><td colspan="7" class="tbl-empty">没有差异</td></tr>'
        : diffs
            .map(
              (item) => `<tr>
                <td><span class="badge ${STATUS_CLS[item.status] ?? 'warn'}">${STATUS_LABEL[item.status] ?? item.status}</span></td>
                <td class="mono">${esc(item.settlement_no)}</td>
                <td class="num">${esc(item.line_net ?? '待补')} ${esc(item.currency)}</td>
                <td class="mono">${esc(item.occurred_on.slice(5))}</td>
                <td class="num">${esc(item.amount_diff ?? '—')}</td>
                <td>${esc(REASON[item.status] ?? '')}</td>
                <td>${esc(FIX[item.status] ?? '')}</td>
              </tr>`,
            )
            .join('')
  }
  const detailRows = byId('reconDetailRows')
  if (detailRows) {
    detailRows.innerHTML =
      run.details.length === 0
        ? '<tr><td colspan="7" class="tbl-empty">期间没有结算单行</td></tr>'
        : run.details
            .map(
              (item) => `<tr>
                <td class="mono">${esc(item.line_id)}</td>
                <td class="mono">${esc(item.settlement_no)}</td>
                <td class="mono">${esc(item.occurred_on.slice(5))}</td>
                <td class="num">${esc(item.line_net ?? '待补')}</td>
                <td class="mono">${esc(item.entry_id ?? '—')}</td>
                <td class="num">${esc(item.amount_diff ?? '—')}</td>
                <td><span class="badge ${STATUS_CLS[item.status] ?? 'warn'}">${STATUS_LABEL[item.status] ?? item.status}</span></td>
              </tr>`,
            )
            .join('')
  }
}

function exportCsv(kind: string): void {
  if (!state.store) return
  const params = new URLSearchParams({ store_id: state.store.id, kind, period: state.period })
  if (kind === 'reconcile') {
    if (!state.latestRun) {
      toast('先跑一次对账再导出', 'warn')
      return
    }
    params.set('run_id', state.latestRun.run_id)
  }
  const anchor = document.createElement('a')
  anchor.href = `/api/v1/finance/export?${params.toString()}`
  anchor.click()
  toast('已开始导出（文件名按 W10 约定）', 'ok')
}

function trace(lineId: string): void {
  const row = state.pnl?.rows.find((item) => item.line_id === lineId)
  if (!row) return
  toast(
    `原始行 ${row.line_id} · 结算单 ${row.settlement_no} · 批次 ${row.cost_card_source ?? '数据缺失'} · 汇率 ${row.fx_rate ?? '缺失'}（${row.fx_date ?? '—'}，${row.fx_source ?? '—'}）`,
    'info',
    6000,
  )
}

function boot(): void {
  byId('pnlRows')?.addEventListener('click', (event) => {
    const button = (event.target as HTMLElement).closest('[data-trace]')
    const lineId = button?.getAttribute('data-trace')
    if (lineId) trace(lineId)
  })
  byId<HTMLInputElement>('pnlPeriod')?.addEventListener('change', () => void reloadPnl())
  const today = new Date()
  const dateInput = byId<HTMLInputElement>('ccDate')
  if (dateInput && !dateInput.value) dateInput.value = today.toISOString().slice(0, 10)
  const fxDate = byId<HTMLInputElement>('fxDate')
  if (fxDate && !fxDate.value) fxDate.value = today.toISOString().slice(0, 10)
  void load()
}

const globals = window as unknown as Record<string, unknown>
globals.reloadPnl = reloadPnl
globals.saveCostCard = saveCostCard
globals.runReconcile = runReconcile
globals.saveFx = saveFx
globals.exportCsv = exportCsv

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
