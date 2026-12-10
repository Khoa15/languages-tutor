import { describe, expect, it } from 'vitest'
import { readSse } from './sse'

function streamOf(chunks: string[]) {
  return new ReadableStream<Uint8Array>({
    start(c) {
      for (const ch of chunks) c.enqueue(new TextEncoder().encode(ch))
      c.close()
    },
  })
}

describe('readSse', () => {
  it('parses events split across chunks and skips heartbeats', async () => {
    const out = []
    for await (const e of readSse(
      streamOf(['event: token\ndata: {"text":"Hel', 'lo"}\n\n: heartbeat\n\nevent: done\ndata: {"message_id":"1"}\n\n']),
    ))
      out.push(e)
    expect(out).toEqual([
      { event: 'token', data: { text: 'Hello' } },
      { event: 'done', data: { message_id: '1' } },
    ])
  })
})
