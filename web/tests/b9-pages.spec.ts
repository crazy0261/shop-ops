import { execFileSync } from 'node:child_process'
import { expect, test, type Page, type APIRequestContext } from '@playwright/test'
import { readServerEnv } from './env'

const dsn = readServerEnv().APP_DB_DSN
const SECRET_TAIL = 'SECRET_TAIL_SHOULD_NOT_LEAK'

function psql(sql: string): string {
  return execFileSync('psql', [dsn, '-t', '-A', '-q', '-v', 'ON_ERROR_STOP=1', '-c', sql], {
    stdio: 'pipe',
  })
    .toString()
    .trim()
}

function clean(): void {
  psql('TRUNCATE plt_model_calls')
  psql('TRUNCATE plt_health_snapshots')
  psql('TRUNCATE core_events')
}

test.beforeAll(async ({ request }) => {
  clean()
  psql(`
    INSERT INTO plt_health_snapshots (dimension, value, detail)
    VALUES ('db', 'ok', 'schema=0016'),
           ('queue', 'backlog', '积压 2 条 / 最老 35 分钟'),
           ('external', 'not_configured', '有连接器未配置'),
           ('model', 'mock', '未配置密钥'),
           ('disk', 'ok', 'data')
  `)
  psql(`
    INSERT INTO core_events (name, aggregate_type, aggregate_id, payload)
    VALUES ('listing.created', 'listing', gen_random_uuid(), '{}'::jsonb),
           ('content.set.created', 'content_set', gen_random_uuid(), '{}'::jsonb),
           ('publish.missed', 'publish_plan', gen_random_uuid(), '{}'::jsonb)
  `)
  const longPrompt = `${'很长的提示词'.repeat(40)} ${SECRET_TAIL}`
  const calls = [
    { capability: '文本文案', prompt: '写一段带货文案' },
    { capability: '图像生成', prompt: longPrompt },
    { capability: '文本文案', prompt: '再写一段' },
  ]
  for (const call of calls) {
    const response = await request.post('/api/v1/platform/models/calls', { data: call })
    expect(response.ok(), await response.text()).toBeTruthy()
  }
})

test.afterAll(() => clean())

async function open(page: Page, path: string): Promise<void> {
  await page.goto(path)
  await page.waitForLoadState('networkidle')
}

test('系统诊断：Worker/模型、健康五维、事件日志与跳转卡', async ({ page }) => {
  await open(page, '/system.html')
  await expect(page.locator('h1')).toContainText('系统诊断')
  await expect(page.locator('#sysWorker')).not.toHaveText('—')
  await expect(page.locator('#sysModel')).toContainText('MOCK')
  await expect(page.locator('#healthRows tr')).toHaveCount(5)
  await expect(page.locator('#healthRows')).toContainText('积压 2 条')
  await expect(page.locator('#evRows tr')).toHaveCount(3)
  await expect(page.locator('main.page')).toContainText('去配置管理')

  await expect(page.getByRole('button', { name: '保存' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '编辑' })).toHaveCount(0)
})

test('模型台：九列、筛选、展开详情且不泄露完整提示词', async ({ page }) => {
  await open(page, '/models.html')
  await expect(page.locator('h1')).toContainText('模型调用记录')
  const headers = await page.locator('#modelRows').first().locator('xpath=ancestor::table').locator('thead th').allTextContents()
  expect(headers.length).toBe(9)
  await expect(page.locator('#modelRows tr[data-call]')).toHaveCount(3)
  await expect(page.locator('#modelRows')).toContainText('MOCK')
  await expect(page.locator('#mfAbility option')).toHaveCount(33)
  await expect(page.locator('#mfSize option')).toHaveCount(3)

  await expect(page.getByRole('button', { name: '运行一次' })).toHaveCount(0)
  expect(await page.locator('main.page').innerText()).not.toContain(SECRET_TAIL)

  await page.locator('#modelRows [data-detail]').first().click()
  await expect(page.locator('#modelRows tr.det')).toHaveCount(1)
  const detail = await page.locator('#modelRows tr.det').innerText()
  expect(detail).toMatch(/[0-9a-f]{64}/)
  expect(detail).not.toContain(SECRET_TAIL)

  await page.selectOption('#mfAbility', '图像生成')
  await expect(page.locator('#modelRows tr[data-call]')).toHaveCount(1)
})
