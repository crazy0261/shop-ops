import { execFileSync } from 'node:child_process'
import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { readServerEnv } from './env'

const dsn = readServerEnv().APP_DB_DSN
let storeId = ''
const products: string[] = []

function psql(sql: string): string {
  return execFileSync('psql', [dsn, '-t', '-A', '-q', '-v', 'ON_ERROR_STOP=1', '-c', sql], {
    stdio: 'pipe',
  })
    .toString()
    .trim()
}

const REPORT = '2026-11-30'
const NO_DATA_DAY = '2026-11-20'

test.beforeAll(async ({ request }) => {
  psql(
    'TRUNCATE ins_gaps, ins_diagnostics, ins_reports, ins_metrics, ins_metric_imports CASCADE',
  )
  psql('TRUNCATE fin_settlements CASCADE')
  storeId = psql("SELECT id FROM cfg_stores WHERE lower(alias) = 'twebt'")
  expect(storeId).not.toBe('')
  for (let index = 1; index <= 8; index += 1) {
    products.push(psql(`INSERT INTO prd_products (title) VALUES ('日报商品${index}') RETURNING id`))
  }
  const rows: Array<Record<string, unknown>> = []
  for (const product of products) {
    rows.push({
      product_id: product,
      stat_date: REPORT,
      gmv: '10.00',
      orders: 2,
      visitors: 100,
      ad_spend: '1.00',
      ad_gmv: '5.00',
      source_row: `md#${product.slice(0, 6)}`,
    })
    for (let offset = 1; offset <= 7; offset += 1) {
      if (offset <= 2) continue
      const day = new Date(`${REPORT}T00:00:00Z`)
      day.setUTCDate(day.getUTCDate() - offset)
      rows.push({
        product_id: product,
        stat_date: day.toISOString().slice(0, 10),
        gmv: '10.00',
        orders: 2,
        visitors: 100,
        ad_spend: '1.00',
        ad_gmv: '5.00',
      })
    }
  }
  const imported = await request.post('/api/v1/insight/metrics/import', {
    data: { store_id: storeId, filename: 'b5b.json', rows },
  })
  expect(imported.ok(), await imported.text()).toBeTruthy()

  psql(
    `INSERT INTO fin_settlements (store_id, platform_no, period_start, period_end, currency, raw)
     VALUES ('${storeId}', 'S-B5B-1', '${REPORT}', '${REPORT}', 'USD',
             '{"lines": [{"line_id": "L1", "occurred_on": "${REPORT}", "gross": "1000.00",
                          "fee": "0.00", "refund": "60.00", "net": "1000.00", "currency": "USD"}]}'::jsonb)`,
  )
  const generated = await request.post(
    `/api/v1/insight/reports/${REPORT}/generate?store_id=${storeId}`,
  )
  expect(generated.ok(), await generated.text()).toBeTruthy()
  const noData = await request.post(
    `/api/v1/insight/reports/${NO_DATA_DAY}/generate?store_id=${storeId}`,
  )
  expect(noData.ok(), await noData.text()).toBeTruthy()
})

test.afterAll(() => {
  psql(
    'TRUNCATE ins_gaps, ins_diagnostics, ins_reports, ins_metrics, ins_metric_imports CASCADE',
  )
  psql('TRUNCATE fin_settlements CASCADE')
  for (const product of products) {
    psql(`DELETE FROM prd_products WHERE id = '${product}'`)
  }
})

async function login(page: Page): Promise<void> {
  await page.goto('/login')
  await page.fill('#password', readServerEnv().APP_PASSWORD)
  await page.click('button[type=submit]')
  await page.waitForURL(/index\.html|\/$/)
}

async function openReport(page: Page): Promise<void> {
  await login(page)
  await page.goto('/report.html')
  await page.waitForLoadState('networkidle')
  await expect(page.locator('#compareRows tr')).toHaveCount(5)
}

test('经营日报：状态卡、KPI 环比、同口径对比、诊断与三件事', async ({ page }) => {
  await openReport(page)
  await expect(page.locator('h1')).toContainText('经营日报')
  await expect(page.locator('#kpiGmvTop')).toContainText('80.00')
  await expect(page.locator('#kpiOrdersTop')).toContainText('16')
  await expect(page.locator('#compareRows')).toContainText('5')
  await expect(page.locator('#productRows tr')).toHaveCount(8)

  const diag = page.locator('#diagRows')
  await expect(diag).toContainText('退款率偏高')
  const things = page.locator('#thingRows tr')
  expect(await things.count()).toBeLessThanOrEqual(3)

  const body = await page.locator('body').innerText()
  expect(body).not.toContain('@aurora')
  expect(body).not.toContain('2,846.30')
})

test('诊断可展开当前行与基线行', async ({ page }) => {
  await openReport(page)
  await page.locator('#diagRows [data-diag]').first().click()
  await expect(page.locator('#traceWrap')).toBeVisible()
  await expect(page.locator('#traceRows tr').first()).toBeVisible()
  await expect(page.locator('#traceRows')).toContainText('当前 T-1')
})

test('无指标日期显示 no_data，不给占位图', async ({ page }) => {
  await openReport(page)
  await page.fill('#rptDate', NO_DATA_DAY)
  await page.getByRole('button', { name: '看日报' }).click()
  await expect(page.locator('#noDataBar')).toBeVisible()
  await expect(page.locator('#noDataBar')).toContainText('no_data')
  await expect(page.locator('#kpiGmvTop')).toContainText('缺失')
  await expect(page.locator('#kpiCards')).toBeEmpty()
})
