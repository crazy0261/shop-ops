import { ApiError, request } from '../api/client'

interface ShellApi {
  toast: (message: string, kind?: string, ms?: number) => void
  openDrawer: (id: string) => void
  closeDrawer: (id: string) => void
}

interface Plugin {
  id: string
  kind: string
  name: string
  fields: string[]
  config: Record<string, unknown>
  secrets: Record<string, string>
  configured: boolean
  status_label: string
  last_test_at: string | null
  last_test_result: string | null
}

const DESCRIPTIONS: Record<string, string> = {
  ali1688: '货源搜索与商品详情（只读买家侧）',
  daren: 'TikTok 公开快照导出与封面',
  designkit: '外部设计任务（终端登录）',
}
const SECRET_FIELDS: Record<string, string[]> = {
  ali1688: ['app_secret'],
  daren: [],
  designkit: ['access_token'],
}
const FIELD_LABELS: Record<string, string> = {
  app_key: 'AppKey',
  app_secret: 'AppSecret',
  auth_url: '授权地址',
  api_base: '网关地址',
  account: '账号',
  snapshot_dir: '快照目录',
  access_token: '访问令牌',
  cli_path: 'CLI 路径',
}

const state = {
  plugins: [] as Plugin[],
  current: null as Plugin | null,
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

async function loadPlugins(): Promise<void> {
  try {
    const data = await request<{ items: Plugin[] }>('/api/v1/settings/plugins')
    state.plugins = data.items
    render()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function render(): void {
  const rows = byId('pluginRows')
  if (!rows) return
  rows.innerHTML = state.plugins
    .map(
      (plugin) => `<tr data-kind="${plugin.kind}">
        <td><b>${esc(plugin.name)}</b><div class="dim mono" style="font-size:10.5px">${esc(plugin.kind)}</div></td>
        <td><span class="badge ${plugin.configured ? 'ok' : 'muted'}">${esc(plugin.status_label)}</span></td>
        <td class="dim">${esc(DESCRIPTIONS[plugin.kind] ?? '')}</td>
        <td class="dim mono" style="font-size:11px">${plugin.last_test_result ? esc(plugin.last_test_result.slice(0, 40)) : '—'}</td>
        <td>
          <button class="linkbtn" data-config="${plugin.kind}">配置</button> ·
          <button class="linkbtn" data-test="${plugin.kind}">测试连接</button>
        </td>
      </tr>`,
    )
    .join('')
}

function openDrawer(kind: string): void {
  const plugin = state.plugins.find((item) => item.kind === kind)
  if (!plugin) return
  state.current = plugin
  setText('plTitle', plugin.name)
  setText('plSub', `${plugin.kind} · 字段固定，白名单外字段被拒绝`)
  const host = byId('plFields')
  if (host) {
    const secrets = SECRET_FIELDS[kind] ?? []
    host.innerHTML = plugin.fields
      .map((field) => {
        const label = FIELD_LABELS[field] ?? field
        if (secrets.includes(field)) {
          const masked = plugin.secrets[field] ?? '未配置'
          return `<div class="field"><span class="label">${esc(label)}</span><input class="input mono" type="password" data-field="${field}" autocomplete="new-password" placeholder="${esc(masked)}"><span class="hint">已配置：${esc(masked)}；留空表示不修改。</span></div>`
        }
        const value = plugin.config[field] ?? ''
        return `<div class="field"><span class="label">${esc(label)}</span><input class="input mono" data-field="${field}" value="${esc(value)}"></div>`
      })
      .join('')
  }
  const result = byId('plTestResult')
  if (result) {
    result.style.display = plugin.last_test_result ? '' : 'none'
    result.textContent = plugin.last_test_result ?? ''
  }
  shell().openDrawer('pluginDrawer')
}

async function savePlugin(): Promise<void> {
  const plugin = state.current
  if (!plugin) return
  const fields: Record<string, string> = {}
  document.querySelectorAll<HTMLInputElement>('[data-field]').forEach((input) => {
    const key = input.getAttribute('data-field')
    if (key) fields[key] = input.value
  })
  try {
    const saved = await request<Plugin>(`/api/v1/settings/plugins/${plugin.kind}`, {
      method: 'PUT',
      body: JSON.stringify({ fields }),
    })
    toast(`${saved.name} 已保存：${saved.configured ? '已配置' : '未配置'}；密钥只显掩码`, 'ok', 4200)
    shell().closeDrawer('pluginDrawer')
    await loadPlugins()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4600)
  }
}

async function testPlugin(kind?: string): Promise<void> {
  const target = kind ?? state.current?.kind
  if (!target) return
  try {
    const result = await request<{ ok: boolean; message: string }>(
      `/api/v1/settings/plugins/${target}/test`,
      { method: 'POST' },
    )
    const box = byId('plTestResult')
    if (box) {
      box.style.display = ''
      box.textContent = result.message
    }
    toast(result.message, result.ok ? 'ok' : 'warn', 6000)
    await loadPlugins()
  } catch (caught) {
    toast(errorText(caught), 'danger', 4200)
  }
}

function boot(): void {
  byId('pluginRows')?.addEventListener('click', (event) => {
    const target = event.target as HTMLElement
    const config = target.closest<HTMLElement>('[data-config]')?.getAttribute('data-config')
    const test = target.closest<HTMLElement>('[data-test]')?.getAttribute('data-test')
    if (config) openDrawer(config)
    else if (test) void testPlugin(test)
  })
  void loadPlugins()
}

const globals = window as unknown as Record<string, unknown>
globals.loadPlugins = loadPlugins
globals.testPlugin = testPlugin
globals.savePlugin = savePlugin

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot)
else boot()
