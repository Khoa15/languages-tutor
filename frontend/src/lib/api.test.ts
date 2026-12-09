import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError } from './api'

describe('api client', () => {
  afterEach(() => vi.restoreAllMocks())

  it('sends the CSRF cookie as a header on writes and refreshes once on 401', async () => {
    document.cookie = 'csrf=tok123'
    const calls: { url: string; init: RequestInit }[] = []
    let first = true
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push({ url, init })
        if (url.endsWith('/auth/refresh')) return new Response('{}', { status: 200 })
        if (first) {
          first = false
          return new Response('{"error":{"code":"unauthorized","message":"x"}}', { status: 401 })
        }
        return new Response('{"ok":true}', { status: 200 })
      }),
    )
    const out = await api<{ ok: boolean }>('/me/goals', { method: 'POST', body: '{}' })
    expect(out.ok).toBe(true)
    expect(calls.map((c) => c.url)).toEqual(['/api/v1/me/goals', '/api/v1/auth/refresh', '/api/v1/me/goals'])
    expect(new Headers(calls[0].init.headers).get('X-CSRF-Token')).toBe('tok123')
  })

  it('throws ApiError with the server error code', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{"error":{"code":"not_found","message":"goal not found"}}', { status: 404 })),
    )
    await expect(api('/me/goals/x')).rejects.toMatchObject({ status: 404, code: 'not_found' })
    await expect(api('/me/goals/x')).rejects.toBeInstanceOf(ApiError)
  })
})
