import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const webRoot = fileURLToPath(new URL('.', import.meta.url))
const repoRoot = fileURLToPath(new URL('..', import.meta.url))

export default defineConfig({
  testDir: './tests',
  testMatch: /.*\.spec\.ts/,
  timeout: 30_000,
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:5173',
    headless: true,
  },
  globalSetup: './tests/global-setup.ts',
  globalTeardown: './tests/global-teardown.ts',
  webServer: [
    {
      command: `APP_FX_USD_CNY=7.2 "${repoRoot}.venv/bin/python" -m app.roles.api`,
      cwd: `${repoRoot}server`,
      url: 'http://127.0.0.1:8000/openapi.json',
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: 'npm run dev -- --port 5173 --strictPort',
      cwd: webRoot,
      url: 'http://127.0.0.1:5173/login',
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
})
