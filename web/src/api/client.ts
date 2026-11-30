export interface ApiErrorBody {
  code: string
  message: string
  hint: string
  trace_id: string
}

export interface CurrentStore {
  id: string
  name: string
  alias: string
  country: string
  status: string
  is_test: boolean
}

export interface SessionPayload {
  store: CurrentStore | null
  expires_at: string
}

export class ApiError extends Error {
  constructor(
    readonly body: ApiErrorBody,
    readonly status: number,
  ) {
    super(body.message)
    this.name = 'ApiError'
  }
}

interface RequestOptions {
  /** 登录接口自身要展示 401 文案，不能触发跳转。 */
  redirectOn401?: boolean
}

/** 唯一出网点：统一带同源 Cookie，错误按后端约定解析。 */
export async function request<T>(
  path: string,
  init: RequestInit = {},
  options: RequestOptions = {},
): Promise<T> {
  const headers = { 'Content-Type': 'application/json', ...(init.headers ?? {}) }
  const response = await fetch(path, { credentials: 'same-origin', ...init, headers })

  if (!response.ok) {
    const body = await readErrorBody(response)
    if (response.status === 401 && options.redirectOn401 !== false) {
      window.location.assign('/login')
    }
    throw new ApiError(body, response.status)
  }
  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

async function readErrorBody(response: Response): Promise<ApiErrorBody> {
  try {
    return (await response.json()) as ApiErrorBody
  } catch {
    return {
      code: 'internal.error',
      message: '请求失败',
      hint: '',
      trace_id: '-',
    }
  }
}

export function login(password: string): Promise<SessionPayload> {
  return request<SessionPayload>(
    '/api/v1/core/session',
    { method: 'POST', body: JSON.stringify({ password }) },
    { redirectOn401: false },
  )
}

export function currentSession(): Promise<SessionPayload> {
  return request<SessionPayload>('/api/v1/core/session')
}
