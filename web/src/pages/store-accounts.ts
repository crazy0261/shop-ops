import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openDrawer: (id: string) => void
  closeDrawer: (id: string) => void
}

interface Store {
  id: string
  alias: string
  name: string
  status: string
}

interface Account {
  id: string
  store_id: string
  platform_handle: string
  display_name: string | null
  auth_status: 'authorized' | 'expired' | 'not_authorized'
  auth_label: string
  quota_text: string | null
  credentials: Record<string, string>
}

const AUTH_CLS: Record<string, string> = {
  authorized: 'ok',
  expired: 'danger',
  not_authorized: 'muted',
}

const state = {
  storeId: '',
  alias: '',
  accounts: [] as Account[],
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

async function resolveStore(): Promise<void> {
  const params = new URLSearchParams(window.location.search)
  const wanted = params.get('id')
  if (wanted) {
    state.storeId = wanted
    try {
      const data = await request<{ items: Store[] }>('/api/v1/settings/stores')
      const store = data.items.find((item) => item.id === wanted)
      state.alias = store?.alias ?? ''
    } catch {
      state.alias = ''
    }
    return
  }
  const data = await request<{ items: Store[] }>('/api/v1/settings/stores')
  const first = data.items.find((item) => item.status !== 'disabled') ?? data.items[0]
  state.storeId = first?.id ?? ''
  state.alias = first?.alias ?? ''
}

async function loadAccounts(): Promise<void> {
  if (!state.storeId) {
    setText('acctTitle', '发布账号')
    toast('先建店铺，再建发布账号', 'warn', 4200)
    return
  }
  setText('acctTitle', `发布账号 · ${state.alias || state.storeId.slice(0, 8)}`)
  try {
    const data = await request<{ items: Account[] }>(
      `/api/v1/settings/stores/${state.storeId}/accounts`,
    )
    state.accounts = data.items
    render()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function render(): void {
  const authorized = state.accounts.filter((item) => item.auth_status === 'authorized').length
  const expired = state.accounts.filter((item) => item.auth_status === 'expired').length
  const pending = state.accounts.length - authorized - expired
  setText(
    'acctSummary',
    `${state.accounts.length} 个号 · 已授权 ${authorized} · 已过期 ${expired} · 未授权 ${pending}`,
  )
  const rows = byId('acctRows')
  if (!rows) return
  rows.innerHTML =
    state.accounts.length === 0
      ? '<tr><td colspan="6" class="tbl-empty">还没有发布账号</td></tr>'
      : state.accounts
          .map(
            (account) => `<tr>
              <td class="mono">${esc(account.platform_handle)}</td>
              <td>${esc(account.display_name ?? '待补')}</td>
              <td><span class="badge ${AUTH_CLS[account.auth_status] ?? 'muted'}">${esc(account.auth_label)}</span></td>
              <td class="num">${esc(account.quota_text ?? '待补')}</td>
              <td class="mono" style="font-size:11px">${esc(account.credentials.access_token ?? '未配置')}</td>
              <td>
                <button class="linkbtn" data-refresh="${account.id}">刷新授权</button> ·
                <button class="linkbtn" data-expire="${account.id}">标记过期</button>
              </td>
            </tr>`,
          )
          .join('')
}

function openAccountDrawer(): void {
  if (!state.storeId) {
    toast('先建店铺，再建发布账号', 'warn')
    return
  }
  const handle = byId<HTMLInputElement>('acHandle')
  const name = byId<HTMLInputElement>('acName')
  const token = byId<HTMLInputElement>('acToken')
  if (handle) handle.value = ''
  if (name) name.value = ''
  if (token) token.value = ''
  const status = byId<HTMLSelectElement>('acStatus')
  if (status) status.value = 'not_authorized'
  shell().openDrawer('acctDrawer')
}

async function saveAccount(): Promise<void> {
  const body = {
    platform_handle: byId<HTMLInputElement>('acHandle')?.value.trim() ?? '',
    display_name: byId<HTMLInputElement>('acName')?.value.trim() || null,
    auth_status: byId<HTMLSelectElement>('acStatus')?.value ?? 'not_authorized',
    access_token: byId<HTMLInputElement>('acToken')?.value || null,
  }
  try {
    if (!body.platform_handle.startsWith('@')) {
      toast('平台号必须以 @ 开头', 'danger')
      return
    }
    await request(`/api/v1/settings/stores/${state.storeId}/accounts`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
    shell().closeDrawer('acctDrawer')
    toast(`发布账号 ${body.platform_handle} 已保存；令牌只显掩码`, 'ok')
    await loadAccounts()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

async function setStatus(accountId: string, status: string): Promise<void> {
  try {
    await request(`/api/v1/settings/accounts/${accountId}`, {
      method: 'PATCH',
      body: JSON.stringify({ auth_status: status }),
    })
    toast(status === 'authorized' ? '已刷新授权：可用' : '已标记过期：不能用于发布', 'ok', 4200)
    await loadAccounts()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function boot(): void {
  byId('acctRows')?.addEventListener('click', (event) => {
    const target = event.target as HTMLElement
    const refresh = target.closest<HTMLElement>('[data-refresh]')?.getAttribute('data-refresh')
    const expire = target.closest<HTMLElement>('[data-expire]')?.getAttribute('data-expire')
    if (refresh) void setStatus(refresh, 'authorized')
    else if (expire) void setStatus(expire, 'expired')
  })
  void (async () => {
    try {
      await resolveStore()
      await loadAccounts()
    } catch (caught) {
      toast(errorText(caught), 'danger', 4200)
    }
  })()
}

const globals = window as unknown as Record<string, unknown>
globals.loadAccounts = loadAccounts
globals.openAccountDrawer = openAccountDrawer
globals.saveAccount = saveAccount

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
