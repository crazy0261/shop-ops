import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openModal: (id: string) => void
  closeModal: (id: string) => void
  confirm: (opts: {
    title?: string
    body?: string
    okText?: string
    danger?: boolean
    onOk?: () => void
  }) => void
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
  has_goods: boolean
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

const STATUS: Record<string, { cls: string; label: string }> = {
  kept: { cls: 'ok', label: '保留' },
  duplicate: { cls: 'muted', label: '判重命中' },
  quota_dropped: { cls: 'warn', label: '配额剔除' },
  degraded: { cls: 'danger', label: '降级' },
}

let samples: Sample[] = []
let currentVisible: Sample[] = []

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
  return iso.slice(5, 10)
}

function coverBlock(cover: Cover, height: number): string {
  if (cover.state === 'missing' || !cover.url) {
    return `<div style="height:${height}px;width:100%;background:#242429;border:1px dashed #3A3A44;border-radius:5px;display:grid;place-items:center;font-size:9px;color:#8B8B96;text-align:center;line-height:1.3">缺<br>封面</div>`
  }
  return `<div style="height:${height}px;width:100%;background:#242429;border:1px solid #33333C;border-radius:5px;overflow:hidden"><img src="${esc(cover.url)}" alt="${esc(cover.label)}" style="width:100%;height:100%;object-fit:cover" onerror="this.parentElement.textContent='封面加载失败'"></div>`
}

function coverThumb(cover: Cover): string {
  return `<div style="width:38px;height:50px;flex:0 0 auto">${coverBlock(cover, 50)}</div>`
}

function coverBadge(cover: Cover): string {
  if (cover.state === 'temporary') return '<span class="badge info">临时首帧</span>'
  if (cover.state === 'missing') return '<span class="badge danger">缺封面</span>'
  return ''
}

function statusBadge(sample: Sample): string {
  const meta = STATUS[sample.status] ?? STATUS.kept
  return `<span class="badge ${meta.cls}">${meta.label}</span>`
}

function interaction(sample: Sample): string {
  const likes = metric(sample, 'likes')
  const views = metric(sample, 'views')
  if (likes === null || views === null || views === 0) return TBD
  return `${((likes / views) * 100).toFixed(1)}%`
}

function rowHtml(sample: Sample): string {
  const title = sample.title ? esc(sample.title) : TBD
  const author = sample.author ? esc(`@${sample.author}`) : TBD
  const duration = sample.duration_sec ? `${sample.duration_sec}s` : '—'
  const template = sample.template ? esc(sample.template) : TBD
  const comments = fmt(metric(sample, 'comments'))
  return `<tr data-id="${sample.id}" data-status="${sample.status}" data-cover="${sample.cover.state === 'missing' ? 0 : 1}" data-goods="${sample.has_goods ? 1 : 0}">
    <td>
      <div class="row" style="gap:9px;flex-wrap:nowrap">
        ${coverThumb(sample.cover)}
        <div style="min-width:0">
          <div style="font-weight:600;max-width:280px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${title}</div>
          <div class="dim" style="font-size:11px"><span class="mono">${duration}</span> · ${template}</div>
        </div>
      </div>
    </td>
    <td>${author}</td>
    <td><span class="dim">${sample.has_goods ? '有商品卡' : '未挂商品'}</span></td>
    <td class="num">${fmt(metric(sample, 'views'))}<br><span class="dim" style="font-size:11px">${fmt(metric(sample, 'likes'))}</span></td>
    <td class="num">${interaction(sample)}<br><span class="dim" style="font-size:11px">评 ${comments}</span></td>
    <td>${statusBadge(sample)} ${coverBadge(sample.cover)}</td>
    <td class="mono">${dateOf(sample.collected_at)}</td>
  </tr>`
}

function cardHtml(sample: Sample): string {
  const title = sample.title ? esc(sample.title) : '（无标题）'
  const author = sample.author ? esc(`@${sample.author}`) : '未知作者'
  return `<div class="card" data-tkcard data-id="${sample.id}" data-status="${sample.status}" data-cover="${sample.cover.state === 'missing' ? 0 : 1}" data-goods="${sample.has_goods ? 1 : 0}" style="margin-top:0;cursor:pointer">
    ${coverBlock(sample.cover, 150)}
    <div style="padding:8px 10px">
      <div style="font-size:11.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${title}</div>
      <div class="dim" style="font-size:10.5px;margin-top:2px">${author} · ${dateOf(sample.collected_at)}</div>
      <div class="row tight" style="margin-top:6px"><span class="mono" style="font-size:10.5px">${fmt(metric(sample, 'views'))} 播放</span><span class="mono dim" style="font-size:10.5px">${fmt(metric(sample, 'likes'))} 赞</span><span style="margin-left:auto">${statusBadge(sample)}</span></div>
    </div>
  </div>`
}

function libraryHtml(sample: Sample): string {
  const title = sample.title ? esc(sample.title) : '（无标题）'
  const author = sample.author ? esc(`@${sample.author}`) : '未知作者'
  return `<div class="card" style="margin-top:0;cursor:pointer" data-lb="${sample.id}">
    ${coverBlock(sample.cover, 190)}
    <div style="padding:8px 10px">
      <div style="font-size:11.5px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${title}</div>
      <div class="dim" style="font-size:10.5px;margin-top:2px">${author} · ${sample.cover.label}</div>
    </div>
  </div>`
}

function renderStats(list: SampleList): void {
  const counts = list.counts ?? {}
  const total = list.total
  const withCover = list.items.filter((item) => item.cover.state !== 'missing' && item.cover.url).length
  const missing = list.items.filter((item) => item.cover.state === 'missing').length
  const totalNode = byId('tkTotal')
  if (totalNode) totalNode.innerHTML = `${total}<small>条</small>`
  const totalSub = byId('tkTotalSub')
  if (totalSub) totalSub.textContent = total === 0 ? '还没有导入快照' : '来自快照导入'
  const kept = byId('tkKept')
  if (kept) kept.innerHTML = `${counts.kept ?? 0}<small>条</small>`
  const cover = byId('tkCover')
  if (cover) cover.innerHTML = `${withCover}<small>/${total}</small>`
  const noCover = byId('tkNoCover')
  if (noCover) noCover.innerHTML = `${missing}<small>条</small>`
  const duplicate = byId('tkDuplicate')
  if (duplicate) duplicate.innerHTML = `${counts.duplicate ?? 0}<small>条</small>`
  const countsSub = byId('tkCountsSub')
  if (countsSub) {
    countsSub.textContent = `保留 ${counts.kept ?? 0} · 判重 ${counts.duplicate ?? 0} · 配额 ${counts.quota_dropped ?? 0} · 降级 ${counts.degraded ?? 0}`
  }
  const itemsTab = byId('tkCountItems')
  if (itemsTab) itemsTab.textContent = String(total)
  const libraryTab = byId('tkCountLibrary')
  if (libraryTab) libraryTab.textContent = String(withCover)
  const pager = byId('tkPager')
  if (pager) pager.textContent = `共 ${total} 条 · 当前显示 ${currentVisible.length} 条`
}

function activeFilter(): string {
  const chip = document.querySelector<HTMLElement>('[data-f].active')
  return chip?.getAttribute('data-f') ?? 'all'
}

function matches(sample: Sample, filter: string, query: string): boolean {
  const okFilter =
    filter === 'all' ||
    filter === sample.status ||
    (filter === 'missing_cover' && sample.cover.state === 'missing') ||
    (filter === 'has_cover' && sample.cover.state !== 'missing' && sample.cover.url !== null) ||
    (filter === 'has_goods' && sample.has_goods)
  if (!okFilter) return false
  if (!query) return true
  const haystack = [sample.title, sample.author, sample.external_id, sample.template]
    .filter(Boolean)
    .join(' ')
    .toLowerCase()
  return haystack.includes(query)
}

function applyFilter(): void {
  const filter = activeFilter()
  const query = (byId<HTMLInputElement>('tkSearch')?.value ?? '').trim().toLowerCase()
  currentVisible = samples.filter((sample) => matches(sample, filter, query))
  const rows = byId<HTMLTableSectionElement>('tkRows')
  if (rows) {
    rows.innerHTML =
      currentVisible.length === 0
        ? '<tr><td colspan="7" class="tbl-empty">没有符合条件的采集条目</td></tr>'
        : currentVisible.map(rowHtml).join('')
  }
  const cards = byId('tkCards')
  if (cards) {
    cards.innerHTML =
      currentVisible.length === 0
        ? '<div class="empty" style="grid-column:1/-1">没有符合条件的采集条目</div>'
        : currentVisible.map(cardHtml).join('')
  }
  const library = byId('tkLibrary')
  if (library) {
    const covered = currentVisible.filter((item) => item.cover.url)
    library.innerHTML =
      covered.length === 0
        ? '<div class="empty" style="grid-column:1/-1">没有本地封面；缺封面不补占位图</div>'
        : covered.map(libraryHtml).join('')
  }
  const shown = byId('tkShown')
  if (shown) shown.textContent = `显示 ${currentVisible.length} 条`
  const pager = byId('tkPager')
  if (pager) pager.textContent = `共 ${samples.length} 条 · 当前显示 ${currentVisible.length} 条`
}

async function load(): Promise<void> {
  try {
    const data = await request<SampleList>('/api/v1/content/samples?channel=tiktok')
    samples = data.items
    currentVisible = samples
    applyFilter()
    renderStats(data)
  } catch (caught) {
    if (caught instanceof ApiError) {
      toast(`${caught.body.message}${caught.body.hint ? ` · ${caught.body.hint}` : ''}`, 'danger', 4200)
    } else {
      toast('采集条目加载失败，请刷新重试', 'danger')
    }
  }
}

function setTkView(view: 'card' | 'table'): void {
  document.querySelectorAll<HTMLElement>('[data-tkview]').forEach((button) => {
    button.classList.toggle('active', button.getAttribute('data-tkview') === view)
  })
  const table = byId('tkTableView')
  const card = byId('tkCardView')
  if (table) table.style.display = view === 'table' ? '' : 'none'
  if (card) card.style.display = view === 'card' ? '' : 'none'
}

function bindTabs(): void {
  document.querySelectorAll<HTMLElement>('[data-tab="tk"]').forEach((tab) => {
    tab.addEventListener('click', () => {
      document.querySelectorAll<HTMLElement>('[data-tab="tk"]').forEach((item) => {
        item.classList.toggle('active', item === tab)
      })
      const pane = tab.getAttribute('data-paneid')
      document.querySelectorAll<HTMLElement>('[data-pane-group="tk"]').forEach((group) => {
        group.style.display = group.getAttribute('data-pane') === pane ? '' : 'none'
      })
    })
  })
}

let lightboxList: Sample[] = []
let lightboxIndex = 0

function paintLightbox(): void {
  const sample = lightboxList[lightboxIndex]
  if (!sample) return
  const title = byId('lbTitle')
  if (title) title.textContent = sample.title ?? '封面'
  const count = byId('lbCount')
  if (count) count.textContent = `${lightboxIndex + 1} / ${lightboxList.length}`
  const meta = byId('lbMeta')
  if (meta) {
    meta.textContent = `${sample.author ? `@${sample.author}` : '未知作者'} · ${dateOf(sample.collected_at)} · ${sample.cover.label}`
  }
  const stage = byId('lbStage')
  if (stage) {
    stage.innerHTML =
      sample.cover.url && sample.cover.state !== 'missing'
        ? `<img src="${esc(sample.cover.url)}" alt="" style="width:100%;height:100%;object-fit:contain">`
        : '缺封面<br><span id="lbSize">—</span>'
  }
}

function openLB(index: number): void {
  lightboxList = currentVisible.filter((item) => item.cover.url)
  if (lightboxList.length === 0) {
    toast('当前筛选没有本地封面可看；缺封面不补占位图', 'warn')
    return
  }
  lightboxIndex = Math.max(0, Math.min(index, lightboxList.length - 1))
  paintLightbox()
  shell().openModal('m-lightbox')
}

function lbStep(delta: number): void {
  if (lightboxList.length === 0) return
  lightboxIndex = (lightboxIndex + delta + lightboxList.length) % lightboxList.length
  paintLightbox()
}

function pick(item: Record<string, unknown>, keys: string[]): unknown {
  for (const key of keys) {
    const value = item[key]
    if (value !== undefined && value !== null && value !== '') return value
  }
  return null
}

function normalizeSample(item: Record<string, unknown>, keyword: string): Record<string, unknown> {
  const metrics: Record<string, number> = {}
  const rawMetrics = item.metrics
  if (rawMetrics && typeof rawMetrics === 'object') {
    for (const [key, value] of Object.entries(rawMetrics as Record<string, unknown>)) {
      const numeric = Number(value)
      if (value !== null && value !== undefined && value !== '' && Number.isFinite(numeric)) {
        metrics[key] = numeric
      }
    }
  }
  const singles: Array<[string, string[]]> = [
    ['likes', ['likes', 'digg_count', 'like_count']],
    ['views', ['views', 'play_count', 'view_count']],
    ['comments', ['comments', 'comment_count']],
    ['shares', ['shares', 'share_count']],
    ['favorites', ['favorites', 'collect_count']],
  ]
  for (const [target, keys] of singles) {
    if (target in metrics) continue
    const value = pick(item, keys)
    const numeric = value === null ? null : Number(value)
    if (numeric !== null && Number.isFinite(numeric)) metrics[target] = numeric
  }
  const coverUrl = pick(item, ['cover_url', 'cover', 'thumbnail'])
  const rawCover = item.cover
  const cover =
    rawCover && typeof rawCover === 'object'
      ? (rawCover as Record<string, unknown>)
      : typeof coverUrl === 'string'
        ? { official: true, url: coverUrl }
        : null
  return {
    external_id: pick(item, ['external_id', 'video_id', 'aweme_id', 'id']),
    author: pick(item, ['author', 'nickname', 'author_name', 'unique_id']),
    title: pick(item, ['title', 'desc', 'description']),
    fingerprint: pick(item, ['fingerprint', 'p_hash', 'phash', 'cover_phash']),
    duration_sec: pick(item, ['duration_sec', 'duration', 'duration_s']),
    metrics,
    template: pick(item, ['template', 'keyword', 'hashtag']) ?? keyword,
    cover,
    narrative: { goods: item.goods ?? item.product_card ?? null },
  }
}

async function doImport(): Promise<void> {
  const input = byId<HTMLInputElement>('importFile')
  const file = input?.files?.[0]
  if (!file) {
    toast('先选择一个快照 JSON 文件', 'danger')
    return
  }
  try {
    const parsed: unknown = JSON.parse(await file.text())
    let rawItems: unknown[] = []
    if (Array.isArray(parsed)) rawItems = parsed
    else if (parsed && typeof parsed === 'object') {
      const record = parsed as Record<string, unknown>
      const candidate = record.items ?? record.data ?? record.videos
      if (Array.isArray(candidate)) rawItems = candidate
    }
    if (rawItems.length === 0) {
      toast('文件里没有可导入的条目（支持数组或 {"items": [...]}）', 'danger', 4200)
      return
    }
    const keyword = byId<HTMLInputElement>('importKw')?.value.trim() ?? ''
    const limitRaw = Number(byId<HTMLInputElement>('importLimit')?.value ?? 0)
    const limit = Number.isFinite(limitRaw) && limitRaw > 0 ? limitRaw : rawItems.length
    const payload = rawItems
      .slice(0, limit)
      .map((item) => normalizeSample(item as Record<string, unknown>, keyword))
    const result = await request<{ imported: number; skipped: string[]; counts: Record<string, number> }>(
      '/api/v1/content/samples/collect',
      {
        method: 'POST',
        body: JSON.stringify({
          channel: 'tiktok',
          targets: keyword || 'snapshot',
          per_target: 50,
          connected: true,
          copyright: 'unknown',
          samples: payload,
        }),
      },
    )
    shell().closeModal('m-import')
    const counts = result.counts
    toast(
      `已导入 ${result.imported} 条：保留 ${counts.kept ?? 0} · 判重 ${counts.duplicate ?? 0} · 配额 ${counts.quota_dropped ?? 0} · 降级 ${counts.degraded ?? 0}`,
      'ok',
      5200,
    )
    const hint = byId('tkInboxHint')
    if (hint) hint.textContent = `最近导入 ${file.name} · ${result.imported} 条`
    await load()
  } catch (caught) {
    if (caught instanceof ApiError) {
      toast(`${caught.body.message}${caught.body.hint ? ` · ${caught.body.hint}` : ''}`, 'danger', 4600)
    } else if (caught instanceof SyntaxError) {
      toast('JSON 解析失败：文件可能被截断', 'danger', 4200)
    } else {
      toast('导入失败，请检查文件内容', 'danger')
    }
  }
}

async function rerunDedupe(): Promise<void> {
  shell().confirm({
    title: '重跑去重？',
    body: '会对当前工作区全部已入库条目重新计算指纹近重复与同作者同模板配额（最多 3 条），回写保留状态；不会修改播放点赞等原始指标。',
    okText: '确认重跑',
    danger: true,
    onOk: () => {
      void (async () => {
        try {
          const result = await request<{ counts: Record<string, number> }>(
            '/api/v1/content/samples/dedupe',
            { method: 'POST', body: JSON.stringify({ channel: 'tiktok' }) },
          )
          toast(
            `去重已重跑：保留 ${result.counts.kept ?? 0} · 判重 ${result.counts.duplicate ?? 0} · 配额 ${result.counts.quota_dropped ?? 0} · 降级 ${result.counts.degraded ?? 0}`,
            'ok',
            4600,
          )
          await load()
        } catch {
          toast('重跑去重失败', 'danger')
        }
      })()
    },
  })
}

function exportCsv(): void {
  const header = ['视频ID', '标题', '作者', '指纹', '时长(秒)', '播放', '点赞', '评论', '状态', '封面来源', '采集时间']
  const lines = [header.join(',')]
  for (const sample of currentVisible) {
    const row = [
      sample.external_id,
      sample.title ?? '',
      sample.author ?? '',
      sample.fingerprint ?? '',
      sample.duration_sec ?? '',
      metric(sample, 'views') ?? '',
      metric(sample, 'likes') ?? '',
      metric(sample, 'comments') ?? '',
      STATUS[sample.status]?.label ?? sample.status,
      sample.cover.label,
      sample.collected_at ?? '',
    ].map((value) => `"${String(value).replace(/"/g, '""')}"`)
    lines.push(row.join(','))
  }
  const blob = new Blob(['﻿' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
  anchor.href = url
  anchor.download = `TikTok采集_${stamp}.csv`
  anchor.click()
  URL.revokeObjectURL(url)
  toast(`已导出当前筛选 ${currentVisible.length} 条`, 'ok')
}

function boot(): void {
  bindTabs()
  document.querySelectorAll<HTMLElement>('[data-f]').forEach((chip) => {
    chip.addEventListener('click', () => {
      document.querySelectorAll<HTMLElement>('[data-f]').forEach((item) => {
        item.classList.toggle('active', item === chip)
      })
      applyFilter()
    })
  })
  const search = byId<HTMLInputElement>('tkSearch')
  search?.addEventListener('input', applyFilter)
  document.addEventListener('keydown', (event) => {
    if (event.key !== '/') return
    const active = document.activeElement
    if (active && ['INPUT', 'TEXTAREA', 'SELECT'].includes(active.tagName)) return
    event.preventDefault()
    search?.focus()
  })
  byId('tkLibrary')?.addEventListener('click', (event) => {
    const card = (event.target as HTMLElement).closest('[data-lb]')
    const id = card?.getAttribute('data-lb')
    if (!id) return
    const list = currentVisible.filter((item) => item.cover.url)
    openLB(list.findIndex((item) => item.id === id))
  })
  void load()
}

const globals = window as unknown as Record<string, unknown>
globals.setTkView = setTkView
globals.openLB = openLB
globals.lbStep = lbStep
globals.doImport = doImport
globals.rerunDedupe = rerunDedupe
globals.exportCsv = exportCsv

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
