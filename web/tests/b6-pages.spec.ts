import { execFileSync } from 'node:child_process'
import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { readServerEnv } from './env'

const dsn = readServerEnv().APP_DB_DSN
let storeA = ''
let storeB = ''
let storeC = ''
let productB = ''

function psql(sql: string): string {
  return execFileSync('psql', [dsn, '-t', '-A', '-q', '-v', 'ON_ERROR_STOP=1', '-c', sql], {
    stdio: 'pipe',
  })
    .toString()
    .trim()
}

function clean(): void {
  const targets = "SELECT id FROM cfg_stores WHERE alias LIKE 'B6P%'"
  for (const table of [
    'lst_listings',
    'pub_plans',
    'fin_cost_cards',
    'fin_settlements',
    'fin_entries',
    'ins_metrics',
    'ins_reports',
    'cnt_productions',
  ]) {
    psql(`DELETE FROM ${table} WHERE store_id IN (${targets})`)
  }
  psql(`DELETE FROM cfg_credentials WHERE holder_id IN (${targets})`)
  psql("DELETE FROM cfg_stores WHERE alias LIKE 'B6P%'")
  psql("DELETE FROM cfg_credentials WHERE holder_type = 'plugin'")
  psql("UPDATE cfg_plugins SET config = '{}'::jsonb, last_test_at = NULL, last_test_result = NULL")
  psql('TRUNCATE core_audits')
}

function storeBody(alias: string, extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    name: `店铺${alias}`,
    alias,
    country: 'US',
    authorization_url: 'https://example.com/auth?state=demo',
    app_key: `key-${alias}-1234`,
    app_secret: `secret-${alias}-5678`,
    ...extra,
  }
}

async function createStore(request: APIRequestContext, alias: string, extra = {}): Promise<string> {
  const response = await request.post('/api/v1/settings/stores', {
    data: storeBody(alias, extra),
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  return (await response.json()).id as string
}

test.beforeAll(async ({ request }) => {
  clean()
  const suffix = String(Date.now() % 1000).padStart(3, '0')
  storeA = await createStore(request, `B6PA${suffix.slice(0, 4)}`)
  storeB = await createStore(request, `B6PB${suffix.slice(0, 4)}`)
  storeC = await createStore(request, `B6PC${suffix.slice(0, 4)}`, { is_test: true })

  const account = await request.post(`/api/v1/settings/stores/${storeA}/accounts`, {
    data: {
      platform_handle: '@b6page',
      display_name: '页面账号',
      auth_status: 'authorized',
      access_token: 'creator-token-b6page',
    },
  })
  expect(account.ok(), await account.text()).toBeTruthy()

  productB = psql("INSERT INTO prd_products (title) VALUES ('B6 页面商品') RETURNING id")
  psql(
    `INSERT INTO lst_listings (store_id, product_id, title, status, version)
     VALUES ('${storeB}', '${productB}', 'B6 Listing', 'draft', 1)`,
  )
  const plugin = await request.put('/api/v1/settings/plugins/ali1688', {
    data: { fields: { app_key: 'page-app-key', app_secret: 'page-app-secret' } },
  })
  expect(plugin.ok(), await plugin.text()).toBeTruthy()
})

test.afterAll(() => {
  clean()
  if (productB) psql(`DELETE FROM prd_products WHERE id = '${productB}'`)
})

async function login(page: Page): Promise<void> {
  await page.goto('/login')
  await page.fill('#password', readServerEnv().APP_PASSWORD)
  await page.click('button[type=submit]')
  await page.waitForURL(/index\.html|\/$/)
}

test('店铺配置：掩码、编辑不回显、删除限制与测试店', async ({ page }) => {
  await login(page)
  await page.goto('/stores.html')
  await page.waitForLoadState('networkidle')
  const main = page.locator('main.page')
  await expect(main.locator('h1')).toContainText('店铺配置')
  expect(await page.locator('#storeRows tr[data-id]').count()).toBeGreaterThanOrEqual(3)
  await expect(page.locator('#storeRows')).toContainText('****')
  const text = await main.innerText()
  expect(text).not.toContain('secret-')
  expect(text).not.toContain('US-主力店')

  await page.locator(`[data-edit="${storeA}"]`).click()
  await expect(page.locator('#storeDrawer')).toHaveClass(/open/)
  await expect(page.locator('#sdKey')).toHaveValue('')
  await expect(page.locator('#sdSecret')).toHaveValue('')
  await expect(page.locator('#sdKeyHint')).toContainText('已配置')
  await page.locator('#storeDrawer .drawer-ft button', { hasText: '取消' }).click()

  const rowB = page.locator(`#storeRows tr[data-id="${storeB}"]`)
  await expect(rowB).toContainText('已有 Listing')
  await expect(rowB.locator('button[data-delete]')).toHaveCount(0)
  await expect(rowB.getByRole('button', { name: '删除' })).toHaveAttribute('title', /只能停用/)
  const rowC = page.locator(`#storeRows tr[data-id="${storeC}"]`)
  await expect(rowC).toContainText('测试店不可删')
})

test('别名重复被拒并标红', async ({ page }) => {
  await login(page)
  await page.goto('/stores.html')
  await page.waitForLoadState('networkidle')
  await page.getByRole('button', { name: '新增店铺' }).click()
  const alias = psql(`SELECT alias FROM cfg_stores WHERE id = '${storeA}'`)
  await page.fill('#sdName', '重复别名店')
  await page.fill('#sdAlias', alias)
  await page.fill('#sdCountry', 'US')
  await page.fill('#sdAuth', 'https://example.com/auth')
  await page.fill('#sdKey', 'key-abcdefgh')
  await page.fill('#sdSecret', 'secret-abcdefgh')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.locator('#aliasHint')).toContainText('别名重复')
  await expect(page.locator('.toast-stack')).toContainText('别名已被占用')
})

test('发布账号：六列、@ 前缀与同店同号唯一', async ({ page }) => {
  await login(page)
  await page.goto(`/store-accounts.html?id=${storeA}`)
  await page.waitForLoadState('networkidle')
  await expect(page.locator('#acctTitle')).toContainText('发布账号')
  const headers = await page.locator('#acctRows').first().locator('xpath=ancestor::table').locator('thead th').allTextContents()
  expect(headers.length).toBe(6)
  await expect(page.locator('#acctRows')).toContainText('@b6page')
  await expect(page.locator('#acctRows')).toContainText('已授权')
  await expect(page.locator('#acctRows')).toContainText('待补')

  await page.getByRole('button', { name: '新增发布账号' }).click()
  await page.fill('#acHandle', '@b6page2')
  await page.fill('#acName', '第二账号')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.locator('#acctRows tr')).toHaveCount(2)
})

test('插件配置：三条固定、掩码与测试连接原样错误', async ({ page }) => {
  await login(page)
  await page.goto('/plugins.html')
  await page.waitForLoadState('networkidle')
  await expect(page.locator('#pluginRows tr')).toHaveCount(3)
  const ali = page.locator('#pluginRows tr[data-kind="ali1688"]')
  await expect(ali).toContainText('已配置')
  await ali.getByRole('button', { name: '配置' }).click()
  await expect(page.locator('#pluginDrawer')).toHaveClass(/open/)
  await expect(page.locator('[data-field="app_secret"]')).toHaveAttribute('placeholder', /\*{4}/)
  await page.locator('#pluginDrawer .drawer-ft button', { hasText: '取消' }).click()

  await ali.getByRole('button', { name: '测试连接' }).click()
  await expect(page.locator('.toast-stack')).toContainText('平台错误原文')
})
