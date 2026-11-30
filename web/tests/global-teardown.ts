import { execFileSync } from 'node:child_process'
import { readServerEnv } from './env'

export default function globalTeardown(): void {
  const dsn = readServerEnv().APP_DB_DSN
  const sql = `
    DELETE FROM core_sessions
    WHERE store_id = (SELECT id FROM cfg_stores WHERE lower(alias) = 'twebt');
    DELETE FROM cfg_stores WHERE lower(alias) = 'twebt';
  `
  execFileSync('psql', [dsn, '-v', 'ON_ERROR_STOP=1', '-c', sql], { stdio: 'pipe' })
}
