import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { readServerEnv } from './env'

const ids: { full: string; missing: string; noCategory: string; categoryId: string } = {
  full: '',
  missing: '',
  noCategory: '',
  categoryId: '',
}

async function createProduct(
  request: APIRequestContext,
  body: Record<string, unknown>,
): Promise<string> {
  const response = await request.post('/api/v1/products', { data: body })
  expect(response.ok(), await response.text()).toBeTruthy()
  return (await response.json()).id as string
}

test.beforeAll(async ({ request }) => {
  const categories = await (await request.get('/api/v1/sourcing/categories')).json()
  const household = categories.items.find(
    (item: { path: string }) => item.path === '家居收纳',
  )
  ids.categoryId = household.id
  const fields = Object.fromEntries(
    household.required_fields.map((key: string) => [key, key === 'main_image' ? 'main.png' : '1']),
  )
  ids.full = await createProduct(request, {
    title: '家居主图商品',
    category_id: household.id,
    fields,
  })
  ids.missing = await createProduct(request, {
    title: '缺主图商品',
    category_id: household.id,
    status: 'ready',
    fields: { title: '缺主图商品', cost_cents: '100' },
  })
  ids.noCategory = await createProduct(request, {
    title: '无类目商品',
    fields: { title: '无类目商品' },
  })
})

test.afterAll(() => {
  const dsn = readServerEnv().APP_DB_DSN
  execFileSync(
    'psql',
    [
      dsn,
      '-v',
      'ON_ERROR_STOP=1',
      '-c',
      'TRUNCATE prd_variants, prd_assets, prd_field_evidence, prd_products, src_candidates, src_import_batches, src_suppliers CASCADE',
    ],
    { stdio: 'pipe' },
  )
})

async function goto(page: Page, path: string): Promise<void> {
  await page.goto(path)
  await expect(page.locator('h1')).toBeVisible()
}

test('四个页面都能打开', async ({ page }) => {
  await goto(page, '/collect-1688.html')
  await expect(page.locator('h1')).toContainText('1688 选品台')

  await goto(page, '/products.html')
  await expect(page.locator('h1')).toContainText('商品档案')

  await goto(page, `/product-edit.html?id=${ids.full}`)
  await expect(page.locator('.preview-card')).toBeVisible()

  await goto(page, `/product-detail.html?id=${ids.full}`)
  await expect(page.locator('.panel')).toHaveCount(6)
})

test('档案页：七页签、八列、真实分页', async ({ page }) => {
  await goto(page, '/products.html')
  await expect(page.locator('#product-tabs .tab')).toHaveCount(7)
  await expect(page.locator('#product-table th')).toHaveCount(8)
  await expect(page.locator('#pagination-summary')).toContainText(/共 \d+ 行 · 第 1 页 · 每页 20 条/)

  await page.locator('#product-tabs .tab[data-tab="attention"]').click()
  await expect(page.locator('#product-table')).toContainText('缺主图商品')
  await expect(page.locator('#product-table')).not.toContainText('家居主图商品')
})

test('选品台：四页签可点，未连接显示引导', async ({ page }) => {
  await goto(page, '/collect-1688.html')
  await expect(page.locator('#tabs .tab')).toHaveCount(4)

  await page.locator('#tabs .tab[data-tab="purchase"]').click()
  await expect(page.locator('#tab-content')).toContainText('未接入')

  await page.locator('#tabs .tab[data-tab="search"]').click()
  await page.locator('#search-button').click()
  await expect(page.locator('#guide')).toContainText('先连接 1688')
})

test('详情页：六面板，证据有来源、路径、采集时间', async ({ page }) => {
  await goto(page, `/product-detail.html?id=${ids.full}`)
  await expect(page.locator('.panel')).toHaveCount(6)
  const evidence = page.locator('.evidence-row').first()
  await expect(evidence).toContainText('来源')
  await expect(evidence).toContainText('取值路径')
  await expect(evidence).toContainText('采集时间')
})

test('编辑页：五分区 + 左侧预览卡', async ({ page }) => {
  await goto(page, `/product-edit.html?id=${ids.full}`)
  await expect(page.locator('#edit-sections .section')).toHaveCount(5)
  await expect(page.locator('.preview-card')).toContainText('完整度')
})

test('缺失值统一显示待补', async ({ page }) => {
  await goto(page, '/products.html')
  const row = page.locator(`tr[data-id="${ids.noCategory}"]`)
  await expect(row).toContainText('待补')
  await expect(row).not.toContainText('0%')
})

test('导出 CSV：文件名正确、行数与总行数一致', async ({ page, request }) => {
  const listing = await (await request.get('/api/v1/products?tab=all&page_size=100')).json()
  await goto(page, '/products.html')

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.locator('#export-csv').click(),
  ])
  expect(download.suggestedFilename()).toMatch(/^商品档案_.+_\d{14}\.csv$/)
  const path = await download.path()
  expect(path).not.toBeNull()
  const lines = readFileSync(path as string, 'utf8').trim().split('\n')
  expect(lines.length).toBe(listing.total + 1)
})
