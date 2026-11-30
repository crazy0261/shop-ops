import { expect, test, type Page } from '@playwright/test'
import { readServerEnv } from './env'

const password = readServerEnv().APP_PASSWORD

async function submitLogin(page: Page, value: string): Promise<void> {
  await page.goto('/login')
  await page.fill('#password', value)
  await page.click('button[type=submit]')
}

test('正确口令进入空工作台并显示当前店铺', async ({ page }) => {
  await submitLogin(page, password)
  await page.waitForURL('http://127.0.0.1:5173/')

  await expect(page.locator('h1')).toHaveText('空工作台')
  await expect(page.locator('.current-store')).toHaveText('TwebT')
  // 空工作台没有任何业务区块与导航入口。
  await expect(page.locator('nav.sidebar a')).toHaveCount(0)

  // 当前店铺只来自会话接口，不落本地存储；清空后刷新不变。
  await page.evaluate(() => window.localStorage.clear())
  await page.reload()
  await expect(page.locator('.current-store')).toHaveText('TwebT')
})

test('错误口令停留登录页并显示后端提示', async ({ page }) => {
  await submitLogin(page, 'wrong-password')
  await expect(page.locator('#login-error')).toBeVisible()
  await expect(page.locator('#login-error')).toHaveText('口令不正确')
  await expect(page).toHaveURL(/\/login$/)
})

test('无会话访问工作台被重定向到登录页', async ({ page }) => {
  await page.goto('/')
  await page.waitForURL('**/login')
  await expect(page.locator('#password')).toBeVisible()
})
