import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openDrawer: (id: string) => void
  closeDrawer: (id: string) => void
  confirm: (opts: {
    title?: string
    body?: string
    okText?: string
    danger?: boolean
    onOk?: () => void
  }) => void
}

interface Store {
  id: string
  name: string
  alias: string
  country: string
  status: 'enabled' | 'disabled'
  is_test: boolean
  authorization_url: string | null
  authorization_domain: string | null
  credentials: Record<string, string>
  account_count: number
  delete_blockers: string[]
  can_delete: boolean
  delete_denied_reason: string | null
}

const state = {
  stores: [] as Store[],
  editing: null as Store | null,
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

async function loadStores(): Promise<void> {
  try {
    const data = await request<{ items: Store[] }>('/api/v1/settings/stores')
    state.stores = data.items
    render()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function filtered(): Store[] {
  const keyword = (byId<HTMLInputElement>('kw')?.value ?? '').trim().toLowerCase()
  const status = byId<HTMLSelectElement>('st')?.value ?? ''
  return state.stores.filter((store) => {
    if (status && store.status !== status) return false
    if (!keyword) return true
    return [store.name, store.alias, store.country]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(keyword))
  })
}

function render(): void {
  const enabled = state.stores.filter((store) => store.status === 'enabled').length
  const disabled = state.stores.length - enabled
  const tests = state.stores.filter((store) => store.is_test).length
  setText('storeSummary', `共 ${state.stores.length} 家 · 启用 ${enabled} · 停用 ${disabled} · 测试店 ${tests}`)

  const rows = filtered()
  setText('cnt', String(rows.length))
  const tbody = byId('storeRows')
  if (!tbody) return
  if (rows.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7" class="tbl-empty">没有符合条件的店铺</td></tr>'
    return
  }
  tbody.innerHTML = rows
    .map((store) => {
      const status =
        store.status === 'enabled'
          ? '<span class="badge ok">启用</span>'
          : '<span class="badge muted">停用</span>'
      const testBadge = store.is_test ? ' <span class="badge info">测试店</span>' : ''
      const keyMask = store.credentials.app_key ?? '未配置'
      const secretMask = store.credentials.app_secret ?? '未配置'
      let deleteCell = ''
      if (store.is_test) {
        deleteCell = '<span class="dim">测试店不可删</span>'
      } else if (!store.can_delete) {
        deleteCell = `<button class="linkbtn" disabled title="${esc(store.delete_denied_reason ?? '')}">删除</button><span class="dim" style="font-size:11px;margin-left:4px">${esc(store.delete_blockers.join('、') || '不可删')}</span>`
      } else {
        deleteCell = `<button class="linkbtn" data-delete="${store.id}">删除</button>`
      }
      return `<tr data-id="${store.id}">
        <td><b>${esc(store.name)}</b><div class="dim" style="font-size:11px">${esc(store.authorization_domain ?? '授权地址待补')}</div></td>
        <td class="mono">${esc(store.alias)}${testBadge}</td>
        <td>${esc(store.country)}</td>
        <td>${status}</td>
        <td class="num"><a class="linkbtn" href="store-accounts.html?id=${store.id}">${store.account_count}</a></td>
        <td class="mono" style="font-size:11px">${esc(keyMask)}<br>${esc(secretMask)}</td>
        <td>
          <button class="linkbtn" data-edit="${store.id}">编辑</button> ·
          <button class="linkbtn" data-toggle="${store.id}" data-status="${store.status === 'enabled' ? 'disabled' : 'enabled'}">${store.status === 'enabled' ? '停用' : '启用'}</button> ·
          ${deleteCell}
        </td>
      </tr>`
    })
    .join('')
}

function openStoreDrawer(storeId?: string): void {
  const store = storeId ? state.stores.find((item) => item.id === storeId) ?? null : null
  state.editing = store
  setText('sdTitle', store ? '编辑店铺' : '新增店铺')
  setText('sdSub', store ? '密钥留空表示不修改；填新值即覆盖，旧值不回显。' : '保存后出现在右上角选择器；密钥只写不读。')
  const name = byId<HTMLInputElement>('sdName')
  const alias = byId<HTMLInputElement>('sdAlias')
  const country = byId<HTMLInputElement>('sdCountry')
  const auth = byId<HTMLInputElement>('sdAuth')
  const status = byId<HTMLSelectElement>('sdStatus')
  const key = byId<HTMLInputElement>('sdKey')
  const secret = byId<HTMLInputElement>('sdSecret')
  if (name) name.value = store?.name ?? ''
  if (alias) alias.value = store?.alias ?? ''
  if (country) country.value = store?.country ?? ''
  if (auth) auth.value = store?.authorization_url ?? ''
  if (status) status.value = store?.status ?? 'enabled'
  if (key) key.value = ''
  if (secret) secret.value = ''
  setText('sdKeyLabel', store ? '应用密钥' : '应用密钥 *')
  setText('sdSecretLabel', store ? '应用密码' : '应用密码 *')
  setText('sdKeyHint', store?.credentials.app_key ? `已配置：${store.credentials.app_key}（留空不修改）` : '新建必填')
  setText('sdSecretHint', store?.credentials.app_secret ? `已配置：${store.credentials.app_secret}（留空不修改）` : '新建必填')
  const biz = byId('sdBiz')
  if (biz) {
    const blocked = store && (!store.can_delete || store.is_test)
    biz.style.display = blocked ? '' : 'none'
    setText('sdBizBody', store ? (store.delete_denied_reason ?? '') : '')
  }
  shell().openDrawer('storeDrawer')
}

async function saveStore(): Promise<void> {
  const body = {
    name: byId<HTMLInputElement>('sdName')?.value.trim() ?? '',
    alias: byId<HTMLInputElement>('sdAlias')?.value.trim() ?? '',
    country: byId<HTMLInputElement>('sdCountry')?.value.trim() ?? '',
    authorization_url: byId<HTMLInputElement>('sdAuth')?.value.trim() ?? '',
    app_key: byId<HTMLInputElement>('sdKey')?.value ?? '',
    app_secret: byId<HTMLInputElement>('sdSecret')?.value ?? '',
  }
  try {
    if (state.editing) {
      await request(`/api/v1/settings/stores/${state.editing.id}`, {
        method: 'PATCH',
        body: JSON.stringify(body),
      })
      toast(`店铺「${body.alias}」已更新`, 'ok')
    } else {
      await request('/api/v1/settings/stores', { method: 'POST', body: JSON.stringify(body) })
      toast(`店铺「${body.alias}」已保存；密钥只显掩码`, 'ok')
    }
    const newStatus = byId<HTMLSelectElement>('sdStatus')?.value
    if (state.editing && newStatus && newStatus !== state.editing.status) {
      await request(`/api/v1/settings/stores/${state.editing.id}/disable`, {
        method: 'POST',
        body: JSON.stringify({ status: newStatus }),
      })
    }
    shell().closeDrawer('storeDrawer')
    await loadStores()
  } catch (caught) {
    if (caught instanceof ApiError) {
      if (caught.status === 409) {
        const alias = byId<HTMLInputElement>('sdAlias')
        if (alias) alias.style.borderColor = '#FF5468'
        const hint = byId('aliasHint')
        if (hint) hint.textContent = '别名重复：全库唯一（含停用店）'
      }
      toast(errorText(caught), 'danger', 4600)
    } else {
      toast('保存失败，请重试', 'danger')
    }
  }
}

async function toggleStatus(storeId: string, status: string): Promise<void> {
  try {
    await request(`/api/v1/settings/stores/${storeId}/disable`, {
      method: 'POST',
      body: JSON.stringify({ status }),
    })
    toast(status === 'enabled' ? '店铺已启用' : '店铺已停用：不再出现在选择器，历史数据仍可查', 'ok', 4200)
    await loadStores()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function confirmDelete(storeId: string): void {
  const store = state.stores.find((item) => item.id === storeId)
  if (!store) return
  shell().confirm({
    title: `删除店铺 ${store.alias}？`,
    body: '删除后不可恢复；空店删除不影响其他店。有业务数据的店只能停用。',
    okText: '确认删除',
    danger: true,
    onOk: () => {
      void (async () => {
        try {
          await request(`/api/v1/settings/stores/${storeId}`, { method: 'DELETE' })
          toast(`店铺「${store.alias}」已删除`, 'ok')
          await loadStores()
        } catch (caught) {
          toast(errorText(caught), 'danger', 4600)
        }
      })()
    },
  })
}

function exportStores(): void {
  const anchor = document.createElement('a')
  anchor.href = '/api/v1/settings/export?kind=stores'
  anchor.click()
  toast('已开始导出：密钥只出掩码', 'ok')
}

function boot(): void {
  byId('kw')?.addEventListener('input', render)
  byId('st')?.addEventListener('change', render)
  byId('storeRows')?.addEventListener('click', (event) => {
    const target = event.target as HTMLElement
    const editId = target.closest<HTMLElement>('[data-edit]')?.getAttribute('data-edit')
    const deleteId = target.closest<HTMLElement>('[data-delete]')?.getAttribute('data-delete')
    const toggle = target.closest<HTMLElement>('[data-toggle]')
    if (editId) openStoreDrawer(editId)
    else if (deleteId) confirmDelete(deleteId)
    else if (toggle) {
      const id = toggle.getAttribute('data-toggle')
      const status = toggle.getAttribute('data-status')
      if (id && status) void toggleStatus(id, status)
    }
  })
  void loadStores()
}

const globals = window as unknown as Record<string, unknown>
globals.loadStores = loadStores
globals.openStoreDrawer = openStoreDrawer
globals.saveStore = saveStore
globals.exportStores = exportStores

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
