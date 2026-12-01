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

interface MetricMeta {
  current: string | null
  baseline: string | null
  delta_pct: string | null
  days: number
  missing: boolean
}

interface Diagnostic {
  id: string
  rule_code: string
  title: string
  level: 'high' | 'medium' | 'low'
  metric: string | null
  current_value: string | null
  baseline_value: string | null
  delta: string | null
  source_row: string | null
  advice: string | null
}

interface Thing {
  rank: number
  action: string
  owner: string
  why: string
  metric: string | null
  source_row: string | null
  routine: boolean
}

interface ReportDetail {
  id: string
  report_date: string
  status: string
  headline: string
  generated_at: string
  baseline: { product_count?: number; window_days?: number; metrics?: Record<string, MetricMeta> }
  kpis: Record<string, MetricMeta>
  diagnostics: Diagnostic[]
  things: Thing[]
  gaps: Array<{ kind: string; detail: string }>
  products: Array<{
    product_id: string
    title: string
    gmv: string | null
    orders: number | null
    source_row: string | null
  }>
  metrics: Array<{
    product_id: string
    title: string
    stat_date: string
    gmv: string | null
    orders: number | null
    visitors: number | null
    ad_spend: string | null
    ad_gmv: string | null
  }>
}

interface TraceRow {
  role: string
  stat_date: string
  product_id: string
  title: string
  visitors: number | null
  orders: number | null
  gmv: string | null
  ad_spend: string | null
  ad_gmv: string | null
  source_row: string | null
}

const METRIC_LABEL: Record<string, string> = {
  gmv: 'GMV',
  orders: '订单',
  visitors: '曝光',
  ad_spend: '广告花费',
  ad_gmv: '归因 GMV',
}
const LEVEL_LABEL: Record<string, string> = { high: '高', medium: '中', low: '低' }
const LEVEL_CLS: Record<string, string> = { high: 'danger', medium: 'warn', low: 'muted' }

const state = {
  store: null as StoreInfo | null,
  report: null as ReportDetail | null,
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

function numberText(value: string | number | null, metric: string): string {
  if (value === null || value === '') return '缺失'
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return '缺失'
  if (metric === 'orders' || metric === 'visitors') {
    return numeric.toLocaleString('en-US', { maximumFractionDigits: 0 })
  }
  return numeric.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function deltaText(value: string | null): string {
  if (value === null || value === '') return '缺失'
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return '缺失'
  return `${numeric >= 0 ? '+' : ''}${numeric.toFixed(2)}%`
}

function yesterday(): string {
  const day = new Date()
  day.setDate(day.getDate() - 1)
  return day.toISOString().slice(0, 10)
}

async function load(): Promise<void> {
  try {
    const session = await currentSession()
    state.store = session.store
  } catch {
    state.store = null
  }
  setText('rptStore', state.store ? `${state.store.alias} · ${state.store.country}` : '未选择店铺')
  if (!state.store) {
    toast('先选店铺：经营日报一店一份，不做跨店合并', 'warn', 4200)
    return
  }
  const input = byId<HTMLInputElement>('rptDate')
  try {
    const reports = await request<{ items: Array<{ report_date: string }> }>(
      `/api/v1/insight/reports?store_id=${state.store.id}`,
    )
    if (input) {
      input.value = reports.items.length > 0 ? reports.items[0].report_date : yesterday()
    }
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
    if (input) input.value = yesterday()
  }
  await loadReport()
}

async function loadReport(): Promise<void> {
  if (!state.store) return
  const target = byId<HTMLInputElement>('rptDate')?.value || yesterday()
  try {
    state.report = await request<ReportDetail>(
      `/api/v1/insight/reports/${target}?store_id=${state.store.id}`,
    )
    render()
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 404) {
      state.report = null
      toast(`${target} 还没有日报；可以点「重算 T-1」生成`, 'warn', 4600)
      renderEmpty(target)
      return
    }
    toast(errorText(caught), 'danger', 4200)
  }
}

function renderEmpty(target: string): void {
  setText('rptDateLabel', target)
  setText('kpiGmvTop', '—')
  setText('kpiOrdersTop', '—')
  setText('kpiViewsTop', '—')
  setText('kpiSpendTop', '—')
  for (const id of ['kpiGmvSub', 'kpiOrdersSub', 'kpiViewsSub', 'kpiSpendSub']) {
    setText(id, '还没有日报')
  }
  const noData = byId('noDataBar')
  if (noData) {
    noData.style.display = ''
    noData.textContent = `${target} 还没有日报。日报固定 T-1；生成后缺值显示「数据缺失」，不估算。`
  }
  const cards = byId('kpiCards')
  if (cards) cards.innerHTML = ''
  const rows = byId('compareRows')
  if (rows) rows.innerHTML = '<tr><td colspan="5" class="tbl-empty">还没有日报</td></tr>'
  const diag = byId('diagRows')
  if (diag) diag.innerHTML = '<tr><td colspan="6" class="tbl-empty">还没有诊断</td></tr>'
  const things = byId('thingRows')
  if (things) things.innerHTML = '<tr><td colspan="6" class="tbl-empty">还没有日报</td></tr>'
}

function render(): void {
  const report = state.report
  if (!report) return
  setText('rptDateLabel', report.report_date)
  const noData = byId('noDataBar')
  if (noData) {
    noData.style.display = report.status === 'no_data' ? '' : 'none'
    if (report.status === 'no_data') noData.textContent = report.headline
  }

  const kpis = report.kpis ?? {}
  const top = (metric: string): void => {
    const meta = kpis[metric]
    const valueId = { gmv: 'kpiGmvTop', orders: 'kpiOrdersTop', visitors: 'kpiViewsTop', ad_spend: 'kpiSpendTop' }[metric]
    const subId = { gmv: 'kpiGmvSub', orders: 'kpiOrdersSub', visitors: 'kpiViewsSub', ad_spend: 'kpiSpendSub' }[metric]
    if (valueId) setText(valueId, meta ? numberText(meta.current, metric) : '缺失')
    if (subId) {
      setText(
        subId,
        meta
          ? `${report.report_date.slice(5)} · 环比 ${deltaText(meta.delta_pct)}${meta.missing ? ' · 有缺失' : ''}`
          : '缺失',
      )
    }
  }
  top('gmv')
  top('orders')
  top('visitors')
  top('ad_spend')

  const cards = byId('kpiCards')
  if (cards && report.status === 'no_data') {
    cards.innerHTML = ''
  } else if (cards) {
    cards.innerHTML = ['gmv', 'orders', 'visitors', 'ad_spend', 'ad_gmv']
      .map((metric) => {
        const meta = kpis[metric]
        return `<div class="stat" style="background:#16161A"><div class="stat-k">${METRIC_LABEL[metric]}</div><div class="stat-v" style="font-size:18px">${meta ? numberText(meta.current, metric) : '缺失'}</div><div class="stat-sub">环比 ${meta ? deltaText(meta.delta_pct) : '缺失'}${meta?.missing ? ' · 有缺失' : ''}</div></div>`
      })
      .join('')
  }

  const compare = byId('compareRows')
  if (compare && report.status === 'no_data') {
    compare.innerHTML = '<tr><td colspan="5" class="tbl-empty">no_data：没有 T-1 指标，不估算、不给占位图表</td></tr>'
  } else if (compare) {
    compare.innerHTML = ['gmv', 'orders', 'visitors', 'ad_spend', 'ad_gmv']
      .map((metric) => {
        const meta = kpis[metric]
        return `<tr><td>${METRIC_LABEL[metric]}</td><td class="num">${meta ? numberText(meta.current, metric) : '缺失'}</td><td class="num">${meta && meta.baseline !== null ? numberText(meta.baseline, metric) : '无基线'}</td><td class="num">${meta ? deltaText(meta.delta_pct) : '缺失'}</td><td class="num">${meta ? meta.days : '—'}</td></tr>`
      })
      .join('')
  }

  const diag = byId('diagRows')
  if (diag) {
    diag.innerHTML =
      report.diagnostics.length === 0
        ? '<tr><td colspan="6" class="tbl-empty">没有异常诊断</td></tr>'
        : report.diagnostics
            .map(
              (item) => `<tr>
                <td><span class="badge ${LEVEL_CLS[item.level] ?? 'muted'}">${LEVEL_LABEL[item.level] ?? item.level}</span></td>
                <td>${esc(item.title)}</td>
                <td>${esc(item.advice ?? '')}</td>
                <td class="mono" style="font-size:11px">${esc(item.metric ?? '—')} 当前 ${esc(item.current_value ?? '缺失')} / 基线 ${esc(item.baseline_value ?? '缺失')} / 变化 ${esc(item.delta ?? '—')}</td>
                <td class="mono" style="font-size:11px">${esc(item.source_row ?? '—')}</td>
                <td><button class="linkbtn" data-diag="${item.id}">看源数据</button></td>
              </tr>`,
            )
            .join('')
  }

  const things = byId('thingRows')
  if (things) {
    things.innerHTML =
      report.things.length === 0
        ? '<tr><td colspan="6" class="tbl-empty">不足三条就少给，不凑数</td></tr>'
        : report.things
            .map(
              (item) => `<tr>
                <td class="mono">${item.rank}</td>
                <td>${esc(item.action)}</td>
                <td>${esc(item.owner)}</td>
                <td>${esc(item.why)}</td>
                <td class="mono" style="font-size:11px">${esc(item.metric ?? '—')}</td>
                <td>${item.routine ? '<span class="dim">常规动作</span>' : `<span class="mono" style="font-size:11px">${esc(item.source_row ?? '—')}</span>`}</td>
              </tr>`,
            )
            .join('')
  }

  const products = byId('productRows')
  if (products) {
    products.innerHTML =
      report.products.length === 0
        ? '<tr><td colspan="4" class="tbl-empty">还没有 T-1 指标</td></tr>'
        : report.products
            .map(
              (item) => `<tr><td>${esc(item.title)}</td><td class="num">${item.gmv === null ? '缺失' : item.gmv}</td><td class="num">${item.orders === null ? '缺失' : item.orders}</td><td class="mono">${esc(item.source_row ?? '—')}</td></tr>`,
            )
            .join('')
  }
  const gapCount = byId('gapCount')
  if (gapCount) gapCount.textContent = `缺口 ${report.gaps.length} 条`
  const gapBox = byId('gapBox')
  if (gapBox) {
    gapBox.style.display = report.gaps.length === 0 ? 'none' : ''
    gapBox.innerHTML = report.gaps
      .map((gap) => `<b>${esc(gap.kind)}</b> · ${esc(gap.detail)}`)
      .join('<br>')
  }

  const metricRows = byId('metricRows')
  if (metricRows) {
    metricRows.innerHTML =
      report.metrics.length === 0
        ? '<tr><td colspan="6" class="tbl-empty">还没有指标</td></tr>'
        : report.metrics
            .map(
              (item) => `<tr><td class="mono">${esc(item.stat_date.slice(5))}</td><td>${esc(item.title)}</td><td class="num">${item.gmv === null ? '缺失' : item.gmv}</td><td class="num">${item.orders === null ? '缺失' : item.orders}</td><td class="num">${item.visitors === null ? '缺失' : item.visitors}</td><td class="num">${item.ad_spend === null ? '缺失' : item.ad_spend}</td></tr>`,
            )
            .join('')
  }
}

async function showTrace(diagnosticId: string): Promise<void> {
  try {
    const trace = await request<{ current_rows: TraceRow[]; baseline_rows: TraceRow[] }>(
      `/api/v1/insight/diagnostics/${diagnosticId}/trace`,
    )
    const wrap = byId('traceWrap')
    const rows = byId('traceRows')
    const hint = byId('traceHint')
    if (wrap) wrap.style.display = ''
    if (hint) hint.textContent = `溯源：当前 ${trace.current_rows.length} 行 · 基线 ${trace.baseline_rows.length} 行`
    if (rows) {
      rows.innerHTML = [...trace.current_rows, ...trace.baseline_rows]
        .slice(0, 20)
        .map(
          (item) => `<tr>
            <td>${item.role === 'current' ? '当前 T-1' : '基线'}</td>
            <td class="mono">${esc(item.stat_date.slice(5))}</td>
            <td>${esc(item.title)}</td>
            <td class="num">${item.visitors === null ? '缺失' : item.visitors}</td>
            <td class="num">${item.orders === null ? '缺失' : item.orders}</td>
            <td class="num">${item.gmv === null ? '缺失' : item.gmv}</td>
            <td class="num">${item.ad_spend === null ? '缺失' : item.ad_spend}</td>
            <td class="num">${item.ad_gmv === null ? '缺失' : item.ad_gmv}</td>
            <td class="mono">${esc(item.source_row ?? '—')}</td>
          </tr>`,
        )
        .join('')
    }
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function regenerate(): Promise<void> {
  if (!state.store) return
  const target = byId<HTMLInputElement>('rptDate')?.value || yesterday()
  try {
    await request(`/api/v1/insight/reports/${target}/generate?store_id=${state.store.id}`, {
      method: 'POST',
    })
    toast(`已重算 ${target}（同日幂等，不重复写）`, 'ok', 4200)
    await loadReport()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

async function exportCsv(kind: string): Promise<void> {
  if (!state.store) return
  const target = byId<HTMLInputElement>('rptDate')?.value || yesterday()
  const response = await fetch('/api/v1/insight/export', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ store_id: state.store.id, report_date: target, kind }),
  })
  if (!response.ok) {
    toast('导出失败', 'danger')
    return
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = kind === 'metrics' ? 'W11_指标明细.csv' : 'W11_经营日报.csv'
  anchor.click()
  URL.revokeObjectURL(url)
  toast('已开始导出（W11 文件命名）', 'ok')
}

function boot(): void {
  byId('diagRows')?.addEventListener('click', (event) => {
    const button = (event.target as HTMLElement).closest('[data-diag]')
    const id = button?.getAttribute('data-diag')
    if (id) void showTrace(id)
  })
  void load()
}

const globals = window as unknown as Record<string, unknown>
globals.loadReport = loadReport
globals.regenerate = regenerate
globals.exportCsv = exportCsv

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
