import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const SERVER_ENV = fileURLToPath(new URL('../../server/.env', import.meta.url))

export function readServerEnv(): Record<string, string> {
  const entries: Record<string, string> = {}
  for (const line of readFileSync(SERVER_ENV, 'utf8').split('\n')) {
    const trimmed = line.trim()
    if (trimmed === '' || trimmed.startsWith('#')) {
      continue
    }
    const index = trimmed.indexOf('=')
    if (index > 0) {
      entries[trimmed.slice(0, index)] = trimmed.slice(index + 1)
    }
  }
  return entries
}
