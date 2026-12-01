import { execFileSync } from 'node:child_process'
import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { readServerEnv } from './env'

const dsn = readServerEnv().APP_DB_DSN
let storeId = ''
let accountId = ''
let readyPlanId = ''

function psql(sql: string): string {
  return execFileSync('psql', [dsn, '-t', '-A', '-q', '-v', 'ON_ERROR_STOP=1', '-c', sql], {
    stdio: 'pipe',
  })
    .toString()
    .trim()
}

function alignedIso(): string {
  const date = new Date(Date.now() + 60 * 60 * 1000)
  date.setSeconds(0, 0)
  date.setMinutes(Math.ceil(date.getMinutes() / 5) * 5)
  return date.toISOString()
}

function fullPayload(): Record<string, unknown> {
  return {
    copy: 'English copy for the publish page test.',
    hashtags: ['#storage', '#home', '#organizer'],
    media: [{ present: true, checksum_ok: true }],
    cover_ok: true,
    music: 'none',
    disclosure: 'none',
    ai_label: 'no',
    product_id: 'demo-product',
    asset_key: 'asset-b4-page',
  }
}

async function createPlan(request: APIRequestContext): Promise<string> {
  const response = await request.post('/api/v1/publish/plans', {
    data: {
      store_id: storeId,
      account_id: accountId,
      content_type: 'image',
      source_kind: 'manual',
      channel: 'sandbox',
      scheduled_at: alignedIso(),
      timezone: 'UTC',
      payload: fullPayload(),
    },
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  return (await response.json()).id as string
}

test.beforeAll(async ({ request }) => {
  psql(
    'TRUNCATE pub_events, pub_handoffs, pub_remote_status, pub_receipts, pub_authorizations, pub_plans, lst_prechecks CASCADE',
  )
  storeId = psql("SELECT id FROM cfg_stores WHERE lower(alias) = 'twebt'")
  expect(storeId).not.toBe('')
  psql(
    `DELETE FROM cfg_accounts WHERE store_id = '${storeId}' AND platform_handle = '@b4test'`,
  )
  accountId = psql(
    `INSERT INTO cfg_accounts (store_id, platform_handle, auth_status) VALUES ('${storeId}', '@b4test', 'authorized') RETURNING id`,
  )
  psql(
    `INSERT INTO pub_plans
       (store_id, account_id, plan_no, content_type, source_kind, local_status,
        version, channel, scheduled_at, timezone, country, payload)
     VALUES ('${storeId}', '${accountId}', 'B4-MISSED-1', 'image', 'manual', 'missed',
             1, 'sandbox', now() - interval '1 hour', 'UTC', 'US',
             '{"copy": "missed plan"}'::jsonb)`,
  )
  readyPlanId = await createPlan(request)
  const precheck = await request.post(`/api/v1/publish/plans/${readyPlanId}/precheck`)
  expect(precheck.ok(), await precheck.text()).toBeTruthy()
  expect((await precheck.json()).local_status).toBe('ready')
})

test.afterAll(() => {
  psql(
    'TRUNCATE pub_events, pub_handoffs, pub_remote_status, pub_receipts, pub_authorizations, pub_plans, lst_prechecks CASCADE',
  )
  psql(`DELETE FROM cfg_accounts WHERE id = '${accountId}'`)
})

async function login(page: Page): Promise<void> {
  await page.goto('/login')
  await page.fill('#password', readServerEnv().APP_PASSWORD)
  await page.click('button[type=submit]')
  await page.waitForURL(/index\.html|\/$/)
}

async function openPublish(page: Page): Promise<void> {
  await login(page)
  await page.goto('/publish.html')
  await page.waitForLoadState('networkidle')
  await expect(page.locator('#planRows tr')).toHaveCount(2)
}

test('发布工作台：状态条、四统计卡、7 天日历、10 列计划表与配额表', async ({ page }) => {
  await openPublish(page)

  await expect(page.locator('h1')).toContainText('发布工作台')
  await expect(page.locator('#capBar')).toContainText('平台侧不支持')
  await expect(page.locator('#calGrid > div')).toHaveCount(7)

  const headers = await page.locator('#planRows').first().locator('xpath=ancestor::table').locator('thead th').allTextContents()
  expect(headers.length).toBe(10)
  await expect(page.locator('#statTotal')).toContainText('2')
  await expect(page.locator('#quotaRows')).toContainText('@b4test')
  await expect(page.locator('#quotaRows')).toContainText('待补')

  const body = await page.locator('body').innerText()
  expect(body).not.toContain('@aurora')
})

test('漏发置顶高亮，详情显示漏发区块', async ({ page }) => {
  await openPublish(page)
  const firstRow = page.locator('#planRows tr').first()
  await expect(firstRow).toContainText('漏发')
  await expect(firstRow).toHaveClass(/hl-danger/)

  await firstRow.getByText('详情').click()
  await expect(page.locator('#dPlan')).toHaveClass(/open/)
  await expect(page.locator('#missBlock')).toBeVisible()
  await expect(page.locator('#missBlock')).toContainText('漏发不自动补发')
  await page.locator('#dPlan .drawer-ft button', { hasText: '关闭' }).click()
})

test('确认弹窗未勾选时按钮置灰，勾选后可用', async ({ page }) => {
  await openPublish(page)
  const readyRow = page.locator('#planRows tr').filter({ hasText: '待发' })
  await readyRow.getByText('详情').click()
  await expect(page.locator('#dPlan')).toHaveClass(/open/)
  await expect(page.locator('#precheckRows tr')).toHaveCount(12)

  const confirm = page.locator('#btnConfirm')
  await expect(confirm).toBeEnabled()
  await confirm.click()
  await expect(page.locator('#mConfirm')).toHaveClass(/open/)
  const ok = page.locator('#ackOk')
  await expect(ok).toBeDisabled()
  await page.locator('#ackBox').check()
  await expect(ok).toBeEnabled()
  await page.locator('#mConfirm button', { hasText: '取消' }).click()
})
