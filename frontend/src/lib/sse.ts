import { ApiError, rawFetch } from './api'

export type SseEvent = { event: string; data: unknown }

/** Parse a text/event-stream body incrementally. */
export async function* readSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx: number
    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      let event = 'message'
      const data: string[] = []
      for (const line of block.split('\n')) {
        if (line.startsWith('event: ')) event = line.slice(7)
        else if (line.startsWith('data: ')) data.push(line.slice(6))
      }
      if (data.length) yield { event, data: JSON.parse(data.join('\n')) }
    }
  }
}

export async function* postStream(path: string, body: unknown, signal: AbortSignal): AsyncGenerator<SseEvent> {
  const res = await rawFetch(path, { method: 'POST', body: JSON.stringify(body), signal })
  if (!res.ok || !res.body) {
    let code = 'http_error'
    let message = res.statusText
    try {
      const j = await res.json()
      code = j?.error?.code ?? code
      message = j?.error?.message ?? message
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, code, message)
  }
  yield* readSse(res.body)
}
