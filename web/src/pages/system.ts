import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
}

interface HealthItem {
  dimension: string
  value: string | null
  detail: string | null
  captured_at: string | null
  anomaly: { value: string; since: string | null; minutes: number; detail: string | null }
}

interface EventItem {
  id: string
  name: string
  aggregate_type: string
  aggregate_id: string
  delivery_status: string
  occurred_at: string
}

interface Diagnostics {
  runtime: {
    worker: { pending: number; running: number }
    model: string
    db: string
  }
  connectors: Array<{ kind: string; status: string; status_label: string }>
  versions: Array<{ slot: string; version: string }>
  health: { items: HealthItem[]; captured_at: string | null; note?: string }
  events: EventItem[]
}

const DIMENSION_LABEL: Record<string, string> = {
  db: '库',
  queue: '队列积压',
  external: '外部连接器',
  model: '模型通道',
  disk: '素材卷',
}
const VALUE_CLS: Record<string, string> = {
  ok: 'ok',
  backlog: 'warn',
  mock: 'info',
  configured: 'ok',
  not_configured: 'muted',
  auth_failed: 'danger',
  unavailable: 'danger',
  unwritable: 'danger',
}

let diagnostics: Diagnostics | null = null
let keyword = ''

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

function timeText(iso: string | null): string {
  if (!iso) return '—'
  return iso.slice(5, 19).replace('T', ' ')
}

async function loadDiagnostics(): Promise<void> {
  try {
    diagnostics = await request<Diagnostics>('/api/v1/platform/diagnostics')
    render()
  } catch (caught) {
    toast(caught instanceof ApiError ? caught.body.message : '诊断加载失败', 'danger', 4200)
  }
}

function render(): void {
  const data = diagnostics
  if (!data) return
  setText(
    'sysWorker',
    data.runtime.worker.running > 0 ? '运行中' : data.runtime.worker.pending > 0 ? '有积压' : '空闲',
  )
  setText('sysWorkerSub', `pending ${data.runtime.worker.pending} · running ${data.runtime.worker.running}`)
  setText('sysModel', data.runtime.model === 'mock' ? 'MOCK · 演示' : '真实密钥')
  setText('sysDb', data.runtime.db === 'ok' ? '可用' : '不可用')
  setText('sysCaptured', data.health.captured_at ? timeText(data.health.captured_at) : '还没有')

  const health = byId('healthRows')
  if (health) {
    health.innerHTML =
      data.health.items.length === 0
        ? '<tr><td colspan="5" class="tbl-empty">还没有健康快照；调度器会定时采集</td></tr>'
        : data.health.items
            .map(
              (item) => `<tr>
                <td>${esc(DIMENSION_LABEL[item.dimension] ?? item.dimension)}</td>
                <td><span class="badge ${VALUE_CLS[item.value ?? ''] ?? 'muted'}">${esc(item.value ?? '—')}</span></td>
                <td class="dim">${esc(item.detail ?? '—')}</td>
                <td class="mono">${esc(item.anomaly.since ? timeText(item.anomaly.since) : '—')}</td>
                <td class="num">${item.anomaly.minutes}</td>
              </tr>`,
            )
            .join('')
  }
  renderEvents()
}

function renderEvents(): void {
  const rows = byId('evRows')
  if (!rows || !diagnostics) return
  const events = diagnostics.events.filter(
    (event) => !keyword || event.name.toLowerCase().includes(keyword.toLowerCase()),
  )
  setText('evCount', `过滤：${keyword || '全部'} · ${events.length} 条可见`)
  rows.innerHTML =
    events.length === 0
      ? '<tr><td colspan="4" class="tbl-empty">没有符合条件的事件</td></tr>'
      : events
          .map(
            (event) => `<tr>
              <td class="mono">${esc(timeText(event.occurred_at))}</td>
              <td class="mono">${esc(event.name)}</td>
              <td class="mono dim" style="font-size:11px">${esc(event.aggregate_type)} · ${esc(event.aggregate_id.slice(0, 8))}</td>
              <td><span class="badge ${event.delivery_status === 'delivered' ? 'ok' : event.delivery_status === 'failed' ? 'danger' : 'warn'}">${esc(event.delivery_status)}</span></td>
            </tr>`,
          )
          .join('')
}

function exportEvents(): void {
  if (!diagnostics) return
  const lines = ['时间,事件,对象类型,对象ID,投递状态']
  for (const event of diagnostics.events) {
    lines.push(
      [event.occurred_at, event.name, event.aggregate_type, event.aggregate_id, event.delivery_status]
        .map((value) => `"${String(value).replace(/"/g, '""')}"`)
        .join(','),
    )
  }
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `事件日志_${new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
  toast(`已导出 ${diagnostics.events.length} 条事件`, 'ok')
}

function boot(): void {
  byId<HTMLInputElement>('evKw')?.addEventListener('input', (event) => {
    keyword = (event.target as HTMLInputElement).value.trim()
    renderEvents()
  })
  void loadDiagnostics()
}

const globals = window as unknown as Record<string, unknown>
globals.loadDiagnostics = loadDiagnostics
globals.exportEvents = exportEvents

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
