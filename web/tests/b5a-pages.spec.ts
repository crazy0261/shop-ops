import { execFileSync } from 'node:child_process'
import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { readServerEnv } from './env'

const dsn = readServerEnv().APP_DB_DSN
let storeId = ''
let productId = ''

function psql(sql: string): string {
  return execFileSync('psql', [dsn, '-t', '-A', '-q', '-v', 'ON_ERROR_STOP=1', '-c', sql], {
    stdio: 'pipe',
  })
    .toString()
    .trim()
}

test.beforeAll(async ({ request }) => {
  psql(
    'TRUNCATE fin_reconcile_runs, fin_entries, fin_settlements, fin_accounts, fin_cost_cards, fin_fx_rates CASCADE',
  )
  storeId = psql("SELECT id FROM cfg_stores WHERE lower(alias) = 'twebt'")
  expect(storeId).not.toBe('')
  productId = psql("INSERT INTO prd_products (title) VALUES ('资金页测试商品') RETURNING id")
  psql(
    `INSERT INTO fin_cost_cards
       (store_id, product_id, effective_date, purchase, first_leg, packing, source)
     VALUES ('${storeId}', '${productId}', '2026-12-01', 25.00, 5.00, 5.00, 'batch-2')`,
  )
  psql(
    `INSERT INTO fin_entries
       (store_id, entry_type, amount, currency, occurred_on, source)
     VALUES ('${storeId}', 'ad', 10.00, 'USD', '2026-12-01', 'ad-1'),
            ('${storeId}', 'settlement', 90.00, 'USD', '2026-12-02', 'entry-1')`,
  )
  const imported = await request.post('/api/v1/finance/settlements/import', {
    data: {
      store_id: storeId,
      platform_no: 'S-PAGE-1',
      period_start: '2026-12-01',
      period_end: '2026-12-31',
      currency: 'USD',
      lines: [
        {
          line_id: 'L1',
          occurred_on: '2026-12-01',
          gross: '100.00',
          fee: '6.00',
          refund: '4.00',
          net: '90.00',
          currency: 'USD',
          product_id: productId,
        },
      ],
    },
  })
  expect(imported.ok(), await imported.text()).toBeTruthy()
  const fx = await request.put('/api/v1/finance/fx-rates/2026-12-01', {
    data: { base_currency: 'USD', quote_currency: 'CNY', rate: '7.20', source: 'manual' },
  })
  expect(fx.ok(), await fx.text()).toBeTruthy()
})

test.afterAll(() => {
  psql(
    'TRUNCATE fin_reconcile_runs, fin_entries, fin_settlements, fin_accounts, fin_cost_cards, fin_fx_rates CASCADE',
  )
})

async function login(page: Page): Promise<void> {
  await page.goto('/login')
  await page.fill('#password', readServerEnv().APP_PASSWORD)
  await page.click('button[type=submit]')
  await page.waitForURL(/index\.html|\/$/)
}

async function openFinance(page: Page): Promise<void> {
  await login(page)
  await page.goto('/finance.html')
  await page.waitForLoadState('networkidle')
  await expect(page.locator('#pnlRows tr')).toHaveCount(1)
}

test('资金台账：只读条、四状态卡、利润表、成本卡、对账与汇率区', async ({ page }) => {
  await openFinance(page)
  await expect(page.locator('h1')).toContainText('资金台账')
  await expect(page.locator('body')).toContainText('WORLDFIRST SANDBOX')
  await expect(page.locator('body')).toContainText('GMV Max')
  await expect(page.locator('body')).toContainText('只读')

  await expect(page.locator('#pnlRevenue')).toContainText('648.00')
  await expect(page.locator('#pnlLanded')).toContainText('252.00')
  await expect(page.locator('#pnlProfit')).toContainText('324.00')
  await expect(page.locator('#pnlRows')).toContainText('batch-2')

  await expect(page.locator('#ccRows')).toContainText('batch-2')
  await expect(page.locator('#ccRows')).toContainText('35.00')
  await expect(page.locator('#fxRows')).toContainText('7.20')

  const body = await page.locator('body').innerText()
  expect(body).not.toContain('18,640.20')
  expect(body).not.toContain('@aurora')
})

test('跑对账：匹配率与明细来自后端', async ({ page }) => {
  await openFinance(page)
  await page.getByRole('button', { name: '跑对账' }).click()
  await expect(page.locator('#reconSummary')).toContainText('匹配率 100.0%')
  await expect(page.locator('#reconDetailRows tr')).toHaveCount(1)
  await expect(page.locator('#reconDetailRows')).toContainText('匹配')
  await expect(page.locator('#statReconcile')).toContainText('1/1')
})

test('缺汇率时利润显示不完整并列出缺口', async ({ page }) => {
  psql('DELETE FROM fin_fx_rates')
  await openFinance(page)
  await expect(page.locator('#pnlProfit')).toContainText('不完整')
  await expect(page.locator('#pnlGaps')).toBeVisible()
  await expect(page.locator('#pnlGaps')).toContainText('当日无汇率')
})
