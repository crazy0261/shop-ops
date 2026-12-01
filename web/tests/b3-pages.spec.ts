import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'
import { readServerEnv } from './env'

function cleanup(): void {
  const dsn = readServerEnv().APP_DB_DSN
  execFileSync(
    'psql',
    [
      dsn,
      '-v',
      'ON_ERROR_STOP=1',
      '-c',
      'TRUNCATE cnt_production_events, cnt_productions, cnt_batches_gen, cnt_set_assets, cnt_sets, cnt_batches, cnt_samples, pub_plans, core_files CASCADE',
    ],
    { stdio: 'pipe' },
  )
}

test.beforeAll(() => cleanup())
test.afterAll(() => cleanup())

async function goto(page: Page, path: string): Promise<void> {
  await page.goto(path)
  await page.waitForLoadState('networkidle')
}

test('ins 台：四页签、三视图、未连接禁用、无演示数据', async ({ page }) => {
  await goto(page, '/collect-ins.html')
  await expect(page.locator('h1')).toContainText('ins 采集台')
  await expect(page.locator('[data-tab="ins"]')).toHaveCount(4)
  await expect(page.locator('[data-view]')).toHaveCount(3)
  await expect(page.locator('#insStart')).toBeDisabled()
  await expect(page.locator('#insSession')).toContainText('未连小号')
  const body = await page.locator('body').innerText()
  expect(body).not.toContain('aurora')
  expect(body).not.toContain('12 批')

  await page.locator('[data-tab="ins"][data-paneid="dupe"]').click()
  await expect(page.locator('[data-pane="dupe"]')).toBeVisible()
  await expect(page.locator('#insDupeRows')).toContainText('暂无判重命中的帖子')
})

test('TikTok 台：导入快照后四类计数与行来自后端', async ({ page }) => {
  await goto(page, '/collect-tiktok.html')
  await expect(page.locator('h1')).toContainText('TikTok 采集台')
  await expect(page.locator('[data-tab="tk"]')).toHaveCount(4)

  await page.getByRole('button', { name: '导入快照' }).first().click()
  await expect(page.locator('#m-import')).toHaveClass(/open/)
  await page.setInputFiles('#importFile', {
    name: 'snapshot.json',
    mimeType: 'application/json',
    buffer: Buffer.from(
      JSON.stringify([
        {
          id: 'v1',
          author: '作者A',
          title: '收纳箱实拍',
          fingerprint: '00000000000000ff',
          duration: 30,
          likes: 100,
          views: 1000,
          template: '收纳',
          cover_url: 'https://example.com/cover.jpg',
        },
        {
          id: 'v2',
          author: '作者B',
          title: '没有封面的样本',
          fingerprint: '00000000000000aa',
          duration: 40,
          likes: 50,
          views: 500,
          template: '收纳',
        },
      ]),
    ),
  })
  await page.getByRole('button', { name: '开始导入' }).click()
  await expect(page.locator('#tkRows tr')).toHaveCount(2)
  await expect(page.locator('#tkKept')).toContainText('2')
  await expect(page.locator('#tkCover')).toContainText('1/2')
  await expect(page.locator('#tkNoCover')).toContainText('1')
  await expect(page.locator('#tkTable')).toContainText('缺封面')
  await expect(page.locator('#tkTable')).toContainText('保留')

  const body = await page.locator('body').innerText()
  expect(body).not.toContain('Foldable storage box')
  expect(body).not.toContain('@aurora.home.us')
})

test('美图工作室：九分区、五段、工具库、QA 弹层与八段', async ({ page }) => {
  // 工作室要读当前店铺，未登录会被统一跳登录页。
  await page.goto('/login')
  await page.fill('#password', readServerEnv().APP_PASSWORD)
  await page.click('button[type=submit]')
  await page.waitForURL(/index\.html|\/$/)
  await goto(page, '/studio.html')
  await expect(page.locator('h1')).toContainText('好看又能卖')
  await expect(page.locator('.nav-item[data-sec]')).toHaveCount(9)
  await expect(page.locator('.mx')).toHaveCount(6)
  await expect(page.getByText('01', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('包含模块').first()).toBeVisible()
  await expect(page.locator('#videoCard')).toContainText('视频八段')
  await expect(page.locator('#studioAssets')).toContainText('先选商品')

  await page.evaluate(() => {
    ;(window as unknown as { Shell: { openModal: (id: string) => void } }).Shell.openModal('m-qa')
  })
  await expect(page.locator('#m-qa')).toHaveClass(/open/)
  await expect(page.locator('[data-qa]')).toHaveCount(6)
  await expect(page.locator('#qaReviewer')).toBeVisible()

  const body = await page.locator('body').innerText()
  expect(body).not.toContain('55L 大容量')
  expect(body).not.toContain('@aurora')
})
