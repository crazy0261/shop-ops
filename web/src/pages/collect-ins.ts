import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openModal: (id: string) => void
  closeModal: (id: string) => void
}

interface Cover {
  state: 'official' | 'temporary' | 'missing'
  label: string
  url: string | null
  note: string | null
}

interface Sample {
  id: string
  external_id: string
  author: string | null
  title: string | null
  fingerprint: string | null
  duration_sec: string | null
  metrics: Record<string, unknown>
  metrics_missing: string[]
  copyright: string
  template: string | null
  cover: Cover
  status: 'kept' | 'duplicate' | 'quota_dropped' | 'degraded'
  status_label: string
  collected_at: string | null
}

interface SampleList {
  items: Sample[]
  total: number
  counts: Record<string, number>
}

const TBD = '<span class="tbd" title="平台未提供">待补</span>'
const COPY_LABEL: Record<string, string> = {
  unknown: '未知',
  reference: '仅参考',
  authorized: '已授权',
  own: '自有',
}
const COPY_CLS: Record<string, string> = { authorized: 'ok', own: 'info', reference: 'warn', unknown: 'muted' }
const STATUS_LABEL: Record<string, string> = {
  kept: '保留',
  duplicate: '判重命中',
  quota_dropped: '配额剔除',
  degraded: '降级（缺指纹）',
}

let samples: Sample[] = []
let currentId: string | null = null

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

function metric(sample: Sample, key: string): number | null {
  const value = sample.metrics?.[key]
  if (value === undefined || value === null || value === '') return null
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}

function fmt(value: number | null): string {
  if (value === null) return TBD
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`
  return String(value)
}

function dateOf(iso: string | null): string {
  if (!iso) return '—'
  return `${iso.slice(5, 10)} ${iso.slice(11, 16)}`
}

function coverBlock(cover: Cover, height: number, border = false): string {
  if (cover.state === 'missing' || !cover.url) {
    return `<div style="height:${height}px;width:100%;background:#242429;border:1px ${border ? 'dashed #3A3A44' : 'solid #33333C'};border-radius:5px;display:grid;place-items:center;font-size:9px;color:#8B8B96;text-align:center;line-height:1.3">缺<br>封面</div>`
  }
  return `<div style="height:${height}px;width:100%;background:#242429;border:1px solid #33333C;border-radius:5px;overflow:hidden"><img src="${esc(cover.url)}" alt="" style="width:100%;height:100%;object-fit:cover" onerror="this.parentElement.textContent='封面加载失败'"></div>`
}

function copyBadge(copyright: string): string {
  return `<span class="badge ${COPY_CLS[copyright] ?? 'muted'}">${COPY_LABEL[copyright] ?? copyright}</span>`
}

function gridCard(sample: Sample): string {
  return `<article class="card" style="margin-top:0;cursor:pointer" data-id="${sample.id}">
    ${coverBlock(sample.cover, 132)}
    <div style="padding:9px 10px">
      <div class="row" style="justify-content:space-between;gap:6px"><span style="font-size:12px;font-weight:600">${sample.author ? esc(`@${sample.author}`) : '未知作者'}</span><span class="mono" style="font-size:10.5px;color:var(--ink-2)">${fmt(metric(sample, 'likes'))} 赞</span></div>
      <div class="row tight" style="margin-top:6px">${coverBadge(sample.cover)}${copyBadge(sample.copyright)}</div>
    </div>
  </article>`
}

function coverBadge(cover: Cover): string {
  if (cover.state === 'temporary') return '<span class="badge info">临时首帧</span>'
  if (cover.state === 'missing') return '<span class="badge danger">缺封面</span>'
  return '<span class="badge muted">官方封面</span>'
}

function feedItem(sample: Sample): string {
  return `<div class="card" style="margin-top:0;margin-bottom:10px;cursor:pointer" data-id="${sample.id}">
    <div class="card-bd row" style="gap:12px;align-items:flex-start;flex-wrap:nowrap">
      <div style="width:96px;flex:0 0 auto">${coverBlock(sample.cover, 120)}</div>
      <div style="min-width:0">
        <div class="row" style="justify-content:space-between"><b style="font-size:13px">${sample.author ? esc(`@${sample.author}`) : '未知作者'}</b><span class="mono dim" style="font-size:11px">${dateOf(sample.collected_at)}</span></div>
        <div class="dim" style="font-size:12px;margin-top:4px">${sample.title ? esc(sample.title) : '（无标题）'}</div>
        <div class="row tight" style="margin-top:8px"><span class="mono" style="font-size:11px">${fmt(metric(sample, 'likes'))} 赞</span><span class="mono dim" style="font-size:11px">${fmt(metric(sample, 'comments'))} 评论</span>${coverBadge(sample.cover)}${copyBadge(sample.copyright)}</div>
      </div>
    </div>
  </div>`
}

function listRow(sample: Sample): string {
  return `<tr data-id="${sample.id}">
    <td>${sample.title ? esc(sample.title) : '（无标题）'}<div class="dim" style="font-size:11px"><span class="mono">${esc(sample.external_id)}</span> · ${sample.duration_sec ? `${sample.duration_sec}s` : '时长待补'}</div></td>
    <td>${sample.author ? esc(`@${sample.author}`) : TBD}</td>
    <td class="num">${fmt(metric(sample, 'likes'))}<br><span class="dim" style="font-size:11px">${fmt(metric(sample, 'comments'))}</span></td>
    <td>${copyBadge(sample.copyright)}</td>
    <td>${STATUS_LABEL[sample.status] ?? sample.status}</td>
    <td class="mono">${dateOf(sample.collected_at)}</td>
  </tr>`
}

function render(): void {
  const total = samples.length
  const counts = { kept: 0, duplicate: 0, quota_dropped: 0, degraded: 0 }
  for (const sample of samples) counts[sample.status] += 1
  const covered = samples.filter((sample) => sample.cover.state !== 'missing' && sample.cover.url).length
  const onlyReference = samples.filter((sample) => sample.copyright === 'reference').length

  const batches = byId('insBatches')
  if (batches) batches.innerHTML = '0<small>批</small>'
  const coveredNode = byId('insCovered')
  if (coveredNode) coveredNode.innerHTML = `${covered}<small>条</small>`
  const coveredSub = byId('insCoveredSub')
  if (coveredSub) coveredSub.textContent = `${total} 条中 ${covered} 条带原图`
  const dup = byId('insDup')
  if (dup) dup.innerHTML = `${counts.duplicate + counts.quota_dropped}<small>组</small>`
  const ref = byId('insRef')
  if (ref) ref.innerHTML = `${onlyReference}<small>条</small>`
  const materialTab = byId('insCountMaterial')
  if (materialTab) materialTab.textContent = String(total)
  const dupeTab = byId('insCountDupe')
  if (dupeTab) dupeTab.textContent = String(counts.duplicate + counts.quota_dropped)

  const grid = byId('view-grid')
  if (grid) {
    grid.innerHTML =
      total === 0 ? '<div class="empty" style="grid-column:1/-1">还没有素材；未连接小号时不展示演示数据</div>' : samples.map(gridCard).join('')
  }
  const feed = byId('view-feed')
  if (feed) {
    feed.innerHTML = total === 0 ? '<div class="empty">还没有素材</div>' : samples.map(feedItem).join('')
  }
  const rows = byId('insRows')
  if (rows) {
    rows.innerHTML =
      total === 0 ? '<tr><td colspan="6" class="tbl-empty">还没有素材</td></tr>' : samples.map(listRow).join('')
  }
  const dupeRows = byId('insDupeRows')
  if (dupeRows) {
    const dupes = samples.filter((sample) => sample.status === 'duplicate' || sample.status === 'quota_dropped')
    dupeRows.innerHTML =
      dupes.length === 0
        ? '<tr><td colspan="5" class="tbl-empty">暂无判重命中的帖子</td></tr>'
        : dupes
            .map(
              (sample) => `<tr data-id="${sample.id}">
                <td>${sample.title ? esc(sample.title) : '（无标题）'}<div class="dim" style="font-size:11px"><span class="mono">${esc(sample.external_id)}</span></div></td>
                <td>${sample.author ? esc(`@${sample.author}`) : TBD}</td>
                <td class="mono">${sample.fingerprint ? esc(sample.fingerprint) : TBD}</td>
                <td>${STATUS_LABEL[sample.status] ?? sample.status}</td>
                <td class="mono">${dateOf(sample.collected_at)}</td>
              </tr>`,
            )
            .join('')
  }
}

async function load(): Promise<void> {
  try {
    const data = await request<SampleList>('/api/v1/content/samples?channel=ins')
    samples = data.items
    render()
  } catch (caught) {
    if (caught instanceof ApiError) {
      toast(`${caught.body.message}${caught.body.hint ? ` · ${caught.body.hint}` : ''}`, 'danger', 4200)
    } else {
      toast('素材加载失败，请刷新重试', 'danger')
    }
  }
}

function bindTabs(): void {
  document.querySelectorAll<HTMLElement>('[data-tab="ins"]').forEach((tab) => {
    tab.addEventListener('click', () => {
      document.querySelectorAll<HTMLElement>('[data-tab="ins"]').forEach((item) => {
        item.classList.toggle('active', item === tab)
      })
      const pane = tab.getAttribute('data-paneid')
      document.querySelectorAll<HTMLElement>('[data-pane-group="ins"]').forEach((group) => {
        group.style.display = group.getAttribute('data-pane') === pane ? '' : 'none'
      })
    })
  })
}

function bindViews(): void {
  document.querySelectorAll<HTMLElement>('[data-view]').forEach((button) => {
    button.addEventListener('click', () => {
      document.querySelectorAll<HTMLElement>('[data-view]').forEach((item) => {
        item.classList.toggle('active', item === button)
      })
      const view = button.getAttribute('data-view')
      const grid = byId('view-grid')
      const feed = byId('view-feed')
      const list = byId('view-list')
      if (grid) grid.style.display = view === 'grid' ? '' : 'none'
      if (feed) feed.style.display = view === 'feed' ? '' : 'none'
      if (list) list.style.display = view === 'list' ? '' : 'none'
    })
  })
}

function setMode(mode: 'tag' | 'account'): void {
  document.querySelectorAll<HTMLElement>('[data-mode]').forEach((button) => {
    button.classList.toggle('active', button.getAttribute('data-mode') === mode)
  })
  const label = byId('modeLabel')
  const input = byId<HTMLTextAreaElement>('modeInput')
  if (label) label.innerHTML = mode === 'tag' ? '填标签<span class="req">*</span>' : '填账号<span class="req">*</span>'
  if (input) {
    input.placeholder =
      mode === 'tag'
        ? '一行一个，最多 5 个\n例如：storagebox / organizers / smallspaces'
        : '一行一个，最多 5 个\n例如：aurora.ins / home.storage.co'
    input.value = ''
  }
}

function goCollect(): void {
  const collectTab = document.querySelector<HTMLElement>('[data-tab="ins"][data-paneid="collect"]')
  collectTab?.click()
  toast('未连接采集账号：先点「连小号」查看合规说明，按钮才会解禁', 'warn', 4200)
}

function openPost(id: string): void {
  const sample = samples.find((item) => item.id === id)
  if (!sample) return
  currentId = id
  const set = (nodeId: string, text: string): void => {
    const node = byId(nodeId)
    if (node) node.textContent = text
  }
  set('postId', sample.external_id)
  set('postAccount', sample.author ? `@${sample.author}` : '未知作者')
  set('postSize', sample.cover.label)
  set('postSizeTag', `封面 ${sample.cover.label}`)
  set('postDuration', `时长 ${sample.duration_sec ? `${sample.duration_sec}s` : '待补'}`)
  set('postTemplate', `模板 ${sample.template ?? '待补'}`)
  set('postExternal', sample.external_id)
  set('postFingerprint', sample.fingerprint ?? '待补（降级）')
  set('postCollected', dateOf(sample.collected_at))
  set('postStatus', STATUS_LABEL[sample.status] ?? sample.status)
  set('postLikes', fmt(metric(sample, 'likes')).replace(/<[^>]+>/g, ''))
  set('postComments', fmt(metric(sample, 'comments')).replace(/<[^>]+>/g, ''))
  set('postViews', fmt(metric(sample, 'views')).replace(/<[^>]+>/g, ''))
  const copy = byId('postCopy')
  if (copy) {
    copy.textContent = COPY_LABEL[sample.copyright] ?? sample.copyright
    copy.className = `badge ${COPY_CLS[sample.copyright] ?? 'muted'}`
  }
  const image = byId('postImage')
  if (image) {
    image.innerHTML =
      sample.cover.url && sample.cover.state !== 'missing'
        ? `<img src="${esc(sample.cover.url)}" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:6px">`
        : '缺封面<br><span>不补占位图</span>'
  }
  const auth = byId<HTMLSelectElement>('postAuth')
  if (auth) auth.value = sample.copyright
  const note = byId<HTMLTextAreaElement>('postNote')
  if (note) note.value = ''
  const hint = byId('postNoteHint')
  if (hint) hint.style.display = sample.copyright === 'authorized' || sample.copyright === 'own' ? 'block' : 'none'
  shell().openModal('m-post')
}

async function savePost(): Promise<void> {
  if (!currentId) {
    toast('先打开一条帖子', 'danger')
    return
  }
  const auth = byId<HTMLSelectElement>('postAuth')?.value ?? 'unknown'
  const note = byId<HTMLTextAreaElement>('postNote')?.value.trim() ?? ''
  if ((auth === 'authorized' || auth === 'own') && !note) {
    toast('选「已授权 / 自有」必须写备注来源，先补备注', 'danger')
    byId<HTMLTextAreaElement>('postNote')?.focus()
    return
  }
  try {
    await request(`/api/v1/content/samples/${currentId}/copyright`, {
      method: 'POST',
      body: JSON.stringify({ copyright: auth, copyright_note: note || null }),
    })
    shell().closeModal('m-post')
    toast(`已保存：授权状态「${COPY_LABEL[auth] ?? auth}」`, 'ok')
    await load()
  } catch (caught) {
    if (caught instanceof ApiError) {
      toast(`${caught.body.message}${caught.body.hint ? ` · ${caught.body.hint}` : ''}`, 'danger', 4200)
    } else {
      toast('保存失败，请重试', 'danger')
    }
  }
}

function exportCsv(): void {
  const header = ['帖子ID', '作者', '点赞', '评论', '版权', '状态', '采集时间']
  const lines = [header.join(',')]
  for (const sample of samples) {
    lines.push(
      [
        sample.external_id,
        sample.author ?? '',
        metric(sample, 'likes') ?? '',
        metric(sample, 'comments') ?? '',
        COPY_LABEL[sample.copyright] ?? sample.copyright,
        STATUS_LABEL[sample.status] ?? sample.status,
        sample.collected_at ?? '',
      ]
        .map((value) => `"${String(value).replace(/"/g, '""')}"`)
        .join(','),
    )
  }
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
  anchor.href = url
  anchor.download = `ins素材_${stamp}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
  toast(`已导出 ${samples.length} 条`, 'ok')
}

function bindCards(): void {
  const openFromEvent = (event: Event): void => {
    const node = (event.target as HTMLElement).closest('[data-id]')
    const id = node?.getAttribute('data-id')
    if (id) openPost(id)
  }
  byId('view-grid')?.addEventListener('click', openFromEvent)
  byId('view-feed')?.addEventListener('click', openFromEvent)
  byId('insRows')?.addEventListener('click', openFromEvent)
  byId('insDupeRows')?.addEventListener('click', openFromEvent)
}

function boot(): void {
  bindTabs()
  bindViews()
  bindCards()
  void load()
}

const globals = window as unknown as Record<string, unknown>
globals.goCollect = goCollect
globals.setMode = setMode
globals.reloadSamples = () => void load()
globals.exportCsv = exportCsv
globals.openPost = openPost
globals.savePost = savePost

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
