import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'
import { readServerEnv } from './env'

const dsn = readServerEnv().APP_DB_DSN

function psql(sql: string): string {
  return execFileSync('psql', [dsn, '-t', '-A', '-q', '-v', 'ON_ERROR_STOP=1', '-c', sql], {
    stdio: 'pipe',
  })
    .toString()
    .trim()
}

test.beforeAll(() => {
  psql('TRUNCATE core_tasks')
  psql('TRUNCATE core_gaps')
  psql(`
    INSERT INTO core_tasks (kind, status, attempts, max_attempts, reclaim_count, last_error, error_kind)
    VALUES ('core.echo', 'pending', 0, 3, 0, NULL, NULL),
           ('core.echo', 'failed', 3, 3, 0, 'boom', 'RuntimeError'),
           ('core.echo', 'interrupted', 1, 3, 0, NULL, NULL),
           ('media.qa', 'dead', 3, 3, 3, '回收 3 次仍失联，进死信', 'reclaimed'),
           ('core.echo', 'done', 1, 3, 0, NULL, NULL)
  `)
  psql(`
    INSERT INTO core_gaps (kind, scope, ref_id, detail)
    VALUES ('metric', 'insight', 'g1', '曝光缺失'),
           ('field', 'product', 'g2', '重量待补'),
           ('capability', 'platform', 'g3', '无隐私级别参数')
  `)
})

test.afterAll(() => {
  psql('TRUNCATE core_tasks')
  psql('TRUNCATE core_gaps')
})

async function openTasks(page: Page): Promise<void> {
  await page.goto('/tasks.html')
  await page.waitForLoadState('networkidle')
  await expect(page.locator('#taskRows tr')).toHaveCount(5)
}

test('任务中心：六态列表、筛选与三类缺口、无调试入口', async ({ page }) => {
  await openTasks(page)
  await expect(page.locator('h1')).toContainText('任务中心')
  await expect(page.locator('#n-all')).toContainText('5')
  await expect(page.locator('#n-pending')).toContainText('1')
  await expect(page.locator('#n-failed')).toContainText('1')
  await expect(page.locator('#n-dead')).toContainText('1')
  expect(Number(await page.locator('#gapMetricCount').innerText())).toBeGreaterThanOrEqual(1)
  await expect(page.locator('#gapFieldCount')).toContainText('1')
  expect(Number(await page.locator('#gapCapabilityCount').innerText())).toBeGreaterThanOrEqual(3)

  await expect(page.getByRole('button', { name: '新建任务' })).toHaveCount(0)
  const body = await page.locator('main.page').innerText()
  expect(body).not.toContain('建一个必失败任务')
})

test('筛选失败态并人工重排', async ({ page }) => {
  await openTasks(page)
  await page.locator('[data-status="failed"]').click()
  await expect(page.locator('#taskRows tr')).toHaveCount(1)
  await page.locator('#taskRows [data-retry]').click()
  await expect(page.locator('#n-failed')).toContainText('0')
  await expect(page.locator('#n-pending')).toContainText('2')
})
