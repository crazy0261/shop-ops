import { execFileSync } from 'node:child_process'
import { readServerEnv } from './env'

/** 登录后要显示当前店铺，先造一个最早创建的启用店，测试结束再删掉。 */
export default function globalSetup(): void {
  const dsn = readServerEnv().APP_DB_DSN
  const sql = `
    INSERT INTO cfg_stores (name, alias, country, status, is_test, created_at, updated_at)
    SELECT '网页测试店', 'TwebT', 'US', 'enabled', true,
           TIMESTAMPTZ '2000-01-01 00:00:00+00', now()
    WHERE NOT EXISTS (SELECT 1 FROM cfg_stores WHERE lower(alias) = 'twebt');
  `
  execFileSync('psql', [dsn, '-v', 'ON_ERROR_STOP=1', '-c', sql], { stdio: 'pipe' })
}
