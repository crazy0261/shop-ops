import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
}

interface Task {
  id: string
  kind: string
  status: string
  attempts: number
  max_attempts: number
  reclaim_count: number
  last_error: string | null
  error_kind: string | null
  payload: Record<string, unknown>
  created_at: string
  updated_at: string
}

interface Gaps {
  groups: Record<string, Array<{ detail: string; for_date: string | null }>>
  counts: Record<string, number>
}

const STATUS_CLS: Record<string, string> = {
  pending: 'warn',
  running: 'info',
  done: 'ok',
  failed: 'danger',
  interrupted: 'muted',
  cancelled: 'muted',
  dead: 'danger',
}

const state = {
  status: '',
  tasks: [] as Task[],
  timer: 0,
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

function timeText(iso: string | null): string {
  if (!iso) return '—'
  return iso.slice(11, 19)
}

async function loadTasks(): Promise<void> {
  try {
    const query = state.status ? `?status=${state.status}` : ''
    const data = await request<{ items: Task[]; counts: Record<string, number> }>(
      `/api/v1/core/tasks${query}`,
    )
    state.tasks = data.items
    const counts = data.counts
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0)
    setText('n-all', String(total))
    for (const status of ['pending', 'running', 'done', 'failed', 'interrupted', 'cancelled', 'dead']) {
      setText(`n-${status}`, String(counts[status] ?? 0))
    }
    setText('taskSummary', `共 ${total} 条 · 过滤：${state.status || '全部'}`)
    renderTasks()
    scheduleRefresh()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function renderTasks(): void {
  const rows = byId('taskRows')
  if (!rows) return
  rows.innerHTML =
    state.tasks.length === 0
      ? '<tr><td colspan="8" class="tbl-empty">没有符合条件的任务</td></tr>'
      : state.tasks
          .map((task) => {
            const retryable = ['failed', 'interrupted', 'dead'].includes(task.status)
            return `<tr data-id="${task.id}">
              <td class="mono">#${esc(task.id.slice(0, 8))}</td>
              <td class="mono">${esc(task.kind)}</td>
              <td><span class="badge ${STATUS_CLS[task.status] ?? 'muted'}">${esc(task.status)}</span>${task.reclaim_count > 0 ? ` <span class="badge muted">回收 ${task.reclaim_count}/3</span>` : ''}</td>
              <td class="mono">${task.attempts}/${task.max_attempts}</td>
              <td class="mono">${timeText(task.created_at)}</td>
              <td class="mono">${timeText(task.updated_at)}</td>
              <td class="mono dim" style="max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(JSON.stringify(task.payload))}</td>
              <td>${retryable ? `<button class="btn sm" data-retry="${task.id}">重排</button>` : '<span class="dim">—</span>'}</td>
            </tr>`
          })
          .join('')
  const hint = byId('taskError')
  if (hint) hint.textContent = ''
}

function scheduleRefresh(): void {
  window.clearTimeout(state.timer)
  state.timer = window.setTimeout(() => {
    if (document.visibilityState === 'visible') void loadTasks()
    else scheduleRefresh()
  }, 3000)
}

async function retryTask(taskId: string): Promise<void> {
  try {
    await request(`/api/v1/core/tasks/${taskId}/retry`, { method: 'POST' })
    toast(`任务 #${taskId.slice(0, 8)} 已重排为 pending`, 'ok')
    await loadTasks()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

async function loadGaps(): Promise<void> {
  try {
    const data = await request<Gaps>('/api/v1/core/gaps')
    const map: Array<[string, string]> = [
      ['metric', 'gapMetric'],
      ['field', 'gapField'],
      ['capability', 'gapCapability'],
    ]
    for (const [key, id] of map) {
      const host = byId(id)
      const items = data.groups[key] ?? []
      setText(`gap${key.charAt(0).toUpperCase()}${key.slice(1)}Count`, String(items.length))
      if (host) {
        host.innerHTML =
          items.length === 0
            ? '<span class="dim">暂无</span>'
            : items
                .slice(0, 8)
                .map((item) => `<div style="margin-bottom:4px">${esc(item.detail)}</div>`)
                .join('')
      }
    }
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function exportCsv(): void {
  const header = ['ID', '类型', '状态', '尝试', '回收', '创建', '更新', '载荷']
  const lines = [header.join(',')]
  for (const task of state.tasks) {
    lines.push(
      [
        task.id,
        task.kind,
        task.status,
        `${task.attempts}/${task.max_attempts}`,
        task.reclaim_count,
        task.created_at,
        task.updated_at,
        JSON.stringify(task.payload),
      ]
        .map((value) => `"${String(value).replace(/"/g, '""')}"`)
        .join(','),
    )
  }
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `任务清单_${new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
  toast(`已导出 ${state.tasks.length} 条任务`, 'ok')
}

function boot(): void {
  byId('statusChips')?.addEventListener('click', (event) => {
    const chip = (event.target as HTMLElement).closest<HTMLElement>('[data-status]')
    if (!chip) return
    document.querySelectorAll<HTMLElement>('[data-status]').forEach((item) => {
      item.classList.toggle('active', item === chip)
    })
    state.status = chip.getAttribute('data-status') ?? ''
    void loadTasks()
  })
  byId('taskRows')?.addEventListener('click', (event) => {
    const button = (event.target as HTMLElement).closest<HTMLElement>('[data-retry]')
    const id = button?.getAttribute('data-retry')
    if (id) void retryTask(id)
  })
  void loadTasks()
  void loadGaps()
}

const globals = window as unknown as Record<string, unknown>
globals.exportCsv = exportCsv
globals.loadTasks = loadTasks

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
