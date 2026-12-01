import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'
import { readServerEnv } from './env'

const CLEAN_SQL =
  'TRUNCATE prc_decisions, prc_runs, prc_market_inputs, prc_cost_cards, prd_field_evidence, prd_variants, prd_assets, prd_products CASCADE'

test.beforeAll(() => {
  const dsn = readServerEnv().APP_DB_DSN
  execFileSync('psql', [dsn, '-v', 'ON_ERROR_STOP=1', '-c', CLEAN_SQL], { stdio: 'pipe' })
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
      CLEAN_SQL,
    ],
    { stdio: 'pipe' },
  )
})

test('选品定价页：生成排名、九列表格、选品卡六项成本', async ({ page, request }) => {
  const created = await request.post('/api/v1/products', {
    data: { title: '定价页测试商品', fields: { title: '定价页测试商品' } },
  })
  expect(created.ok(), await created.text()).toBeTruthy()
  const product = await created.json()

  const cost = await request.put(`/api/v1/pricing/costs/${product.id}`, {
    data: {
      purchase: '72.00',
      first_leg: '7.20',
      last_leg: '2.00',
      billable_weight: '1.000',
      weight_basis: '实重',
    },
  })
  expect(cost.ok(), await cost.text()).toBeTruthy()
  const market = await request.put(`/api/v1/pricing/market-inputs/${product.id}`, {
    data: {
      market_price: '30.00',
      category_fee_rate: '0.06',
      same_sku_supply: 0,
      price_band: '1',
      review_barrier: '1',
      visual_score: '100',
      scene_count: 10,
      pain_keywords: ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j'],
      source: { manual: true },
    },
  })
  expect(market.ok(), await market.text()).toBeTruthy()

  await page.goto('/pricing.html')
  await expect(page.locator('.page-title')).toHaveText('选品定价')
  await expect(page.locator('text=尚未实现')).toHaveCount(0)

  await page.locator('#regenBtn').click()
  await expect(page.locator('#pfTable tbody tr[data-v]')).toHaveCount(1)
  await expect(page.locator('#pfTable thead th')).toHaveCount(9)
  await expect(page.locator('#kpiWorth')).toContainText('1')

  await page.locator('[data-card]').first().click()
  await expect(page.locator('#pcBody .card-title').first()).toContainText('六项成本')
  await expect(page.locator('#pcBody table tbody tr')).toHaveCount(6)
})
