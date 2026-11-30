import { ApiError, currentSession, request } from '../api/client'

interface QueueItem {
  id: string
  listing_id: string
  listing_title: string
  product_id: string
  seq: number
  status: 'needs_work' | 'queued' | 'uploading' | 'listed' | 'failed' | 'paused'
  interval_sec: number
  attempts: number
  last_error: string | null
  lease_until: string | null
}

const STATUS: Record<string, { cls: string; label: string }> = {
  needs_work: { cls: 'warn', label: '待修' },
  queued: { cls: 'muted', label: '排队中' },
  uploading: { cls: 'info', label: '上传中' },
  listed: { cls: 'ok', label: '已上架' },
  failed: { cls: 'danger', label: '被拒或失败' },
  paused: { cls: 'muted', label: '已暂停' },
}

const state = { items: [] as QueueItem[], rate: 20, running: false }

function shell(): { toast: (m: string, k?: string) => void } {
  return (window as unknown as { Shell: { toast: (m: string, k?: string) => void } }).Shell
}

function toast(message: string, kind = 'ok'): void {
  shell().toast(message, kind)
}

const tbody = document.querySelector<HTMLElement>('#qTable tbody')

function setText(id: string, text: string): void {
  const node = document.getElementById(id)
  if (node !== null) node.textContent = text
}

function count(status: QueueItem['status']): number {
  return state.items.filter((item) => item.status === status).length
}

function render(): void {
  if (tbody === null) return
  const counts = {
    needs: count('needs_work'),
    queued: count('queued'),
    uploading: count('uploading'),
    listed: count('listed'),
    failed: count('failed'),
    paused: count('paused'),
  }
  setText('qNeeds', String(counts.needs))
  setText('qNeedsSub', '预检拦住 · 已退回')
  setText('qQueued', String(counts.queued))
  setText('qQueuedSub', `下一条按 ${state.rate} 秒节奏`)
  setText('qUploading', String(counts.uploading))
  setText('qUploadingSub', `当前节奏 ${state.rate} 秒/条`)
  setText('qListed', String(counts.listed))
  setText('qListedSub', '沙箱在线 · 含商品编号')
  setText('qFailed', String(counts.failed))
  setText('qFailedSub', '失败不自动重试')
  setText('qPaused', String(counts.paused))
  setText('qPausedSub', '人工暂停 · 可恢复')
  const last = state.items.find((item) => item.lease_until !== null)
  setText('qLast', last?.lease_until === null || last === undefined ? '—' : new Date(last.lease_until).toLocaleTimeString('zh-CN'))
  setText(
    'qSummary',
    `队列 ${state.items.length} 条 · 上传中 ${counts.uploading} 条`,
  )
  const rateState = document.getElementById('qState')
  if (rateState !== null) {
    rateState.className = state.running ? 'badge ok' : 'badge warn'
    rateState.innerHTML = `<span class="dot"></span>${state.running ? '运行中' : '已暂停'}`
  }
  if (state.items.length === 0) {
    tbody.innerHTML = '<tr id="qEmpty"><td colspan="7" class="tbl-empty">队列为空</td></tr>'
    return
  }
  tbody.innerHTML = state.items
    .map((item, index) => {
      const status = STATUS[item.status] ?? STATUS.queued
      const progress = item.status === 'listed' ? 100 : item.status === 'failed' ? 100 : item.status === 'uploading' ? 60 : 0
      const next = item.lease_until === null ? '—' : new Date(item.lease_until).toLocaleTimeString('zh-CN')
      return `
      <tr data-key="${item.id}">
        <td class="mono">${String(index + 1).padStart(2, '0')}</td>
        <td><div style="font-weight:650;font-size:12px">${escapeHtml(item.listing_title)}</div><div class="dim mono" style="font-size:10.5px">#${escapeHtml(item.product_id.slice(0, 8))}</div></td>
        <td class="mono">${escapeHtml(item.listing_id.slice(0, 8))}</td>
        <td><span class="badge ${status.cls}">${status.label}</span><div class="dim" style="font-size:10.5px;margin-top:3px">${escapeHtml(item.last_error ?? `尝试 ${item.attempts} 次`)}</div></td>
        <td>
          <div class="row tight" style="flex-wrap:nowrap">
            <div style="flex:1;height:5px;background:var(--panel-3);border-radius:3px;overflow:hidden;min-width:64px"><div style="width:${progress}%;height:100%;background:${item.status === 'failed' ? 'var(--danger)' : 'var(--cyan)'}"></div></div>
            <span class="mono" style="font-size:10.5px">${progress}%</span>
          </div>
          <div class="dim" style="font-size:10.5px;margin-top:3px">${item.status === 'uploading' ? '执行中' : item.status === 'queued' ? '等待领取' : '已结束'}</div>
        </td>
        <td class="mono">${next}</td>
        <td><button class="btn sm ghost" data-skip="${item.id}">跳过</button></td>
      </tr>`
    })
    .join('')
}

function escapeHtml(value: string): string {
  return String(value).replace(/[&<>"']/g, (char) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char,
  )
}

async function load(): Promise<void> {
  try {
    const session = await currentSession()
    if (session.store === null) {
      tbody!.innerHTML = '<tr><td colspan="7" class="tbl-empty">先选择店铺</td></tr>'
      return
    }
    const payload = await request<{ items: QueueItem[] }>(
      `/api/v1/listings/queue?store_id=${session.store.id}`,
    )
    state.items = payload.items
    render()
  } catch (caught) {
    if (caught instanceof ApiError && caught.status === 401) return
    toast('队列加载失败', 'danger')
  }
}

document.querySelectorAll<HTMLElement>('#qRates .chip').forEach((chip) => {
  chip.addEventListener('click', () => {
    state.rate = Number(chip.getAttribute('data-r') ?? '20')
    for (const node of document.querySelectorAll('#qRates .chip')) node.classList.remove('active')
    chip.classList.add('active')
    render()
    toast(`节奏已显示为 ${state.rate} 秒/条（修改节奏接口未开放）`, 'warn')
  })
})
document.getElementById('qStart')?.addEventListener('click', () => {
  state.running = true
  render()
  toast('队列执行由后端 worker 推进；本页只读展示', 'warn')
})
document.querySelectorAll('.btn.ghost').forEach((button) => {
  if (button.textContent?.trim() === '暂停') {
    button.addEventListener('click', () => {
      state.running = false
      render()
      toast('暂停按钮需要队列控制接口，本版未开放', 'warn')
    })
  }
})
document.querySelectorAll('.btn').forEach((button) => {
  const label = button.textContent?.trim()
  if (label !== '重试失败项' && label !== '跳过当前') return
  button.addEventListener('click', () => toast(`${label}：重试/跳过接口未在 D3 的 14 条接口内`, 'warn'))
})
tbody?.addEventListener('click', (event) => {
  const target = (event.target as HTMLElement).closest<HTMLElement>('[data-skip]')
  if (target !== null) toast('跳过当前：接口未在 D3 的 14 条接口内', 'warn')
})

void load()
