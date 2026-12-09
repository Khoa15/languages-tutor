// REST client for tutor-api. Same origin via Caddy; auth lives in httpOnly cookies set by the
// server, so the SPA never sees tokens. Every write sends the CSRF cookie back as a header.

export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export const API_BASE = '/api/v1'

export function readCookie(name: string): string | undefined {
  return document.cookie
    .split('; ')
    .find((c) => c.startsWith(name + '='))
    ?.split('=')[1]
}

let refreshing: Promise<boolean> | null = null

async function ensureCsrf(): Promise<string> {
  let token = readCookie('csrf')
  if (!token) {
    await fetch(`${API_BASE}/auth/csrf`, { credentials: 'same-origin' })
    token = readCookie('csrf')
  }
  return token ?? ''
}

export function refreshSession(): Promise<boolean> {
  if (!refreshing) {
    refreshing = (async () => {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'X-CSRF-Token': await ensureCsrf() },
      })
      return res.ok
    })().finally(() => {
      refreshing = null
    })
  }
  return refreshing
}

export async function rawFetch(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
  const method = (init.method ?? 'GET').toUpperCase()
  const headers = new Headers(init.headers)
  if (method !== 'GET' && method !== 'HEAD') headers.set('X-CSRF-Token', await ensureCsrf())
  if (init.body && typeof init.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers, credentials: 'same-origin' })
  // Access token lives ~15 min: on 401 refresh once and retry.
  if (res.status === 401 && retry && !path.startsWith('/auth/')) {
    if (await refreshSession()) return rawFetch(path, init, false)
  }
  return res
}

export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await rawFetch(path, init)
  if (!res.ok) {
    let code = 'http_error'
    let message = res.statusText
    try {
      const body = await res.json()
      code = body?.error?.code ?? code
      message = body?.error?.message ?? message
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, code, message)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export const post = <T,>(path: string, body?: unknown) =>
  api<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: 'PUT', body: JSON.stringify(body) })
export const patch = <T,>(path: string, body: unknown) =>
  api<T>(path, { method: 'PATCH', body: JSON.stringify(body) })
export const del = <T = void,>(path: string) => api<T>(path, { method: 'DELETE' })
