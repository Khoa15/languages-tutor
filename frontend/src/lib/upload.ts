// Resumable chunked upload: 8 MB parts through tutor-api (no object storage in the MVP).
// The upload id is remembered per file in localStorage, so a reload or a dropped connection
// resumes with only the missing parts.
import { ApiError, api, post, rawFetch } from './api'
import type { DocumentItem } from './types'

export const MAX_FILE_BYTES = 500 * 1024 * 1024
export const ACCEPTED = ['pdf', 'docx', 'txt', 'md']
const CONCURRENCY = 3
const PART_RETRIES = 3

interface UploadState {
  upload_id: string
  document_id: string
  part_size: number
  total_parts: number
  received_parts: number[]
  status?: string
}

export function fileKey(f: { name: string; size: number; lastModified: number }) {
  return `lt-upload:${f.name}:${f.size}:${f.lastModified}`
}

export function validateFile(f: File): string | null {
  const ext = f.name.split('.').pop()?.toLowerCase() ?? ''
  if (!ACCEPTED.includes(ext)) return 'Chỉ hỗ trợ PDF, DOCX, TXT và MD.'
  if (f.size === 0) return 'File rỗng.'
  if (f.size > MAX_FILE_BYTES) return 'File vượt quá 500 MB.'
  return null
}

export function missingParts(total: number, received: number[]): number[] {
  const got = new Set(received)
  return Array.from({ length: total }, (_, i) => i + 1).filter((n) => !got.has(n))
}

async function start(file: File): Promise<UploadState> {
  const key = fileKey(file)
  const saved = localStorage.getItem(key)
  if (saved) {
    try {
      const st = await api<UploadState>(`/me/documents/uploads/${saved}`)
      if (st.status === 'open') return st
    } catch {
      /* expired or gone: start over */
    }
    localStorage.removeItem(key)
  }
  const st = await post<UploadState>('/me/documents/uploads', { filename: file.name, size: file.size })
  localStorage.setItem(key, st.upload_id)
  return st
}

async function sendPart(st: UploadState, file: File, n: number) {
  const blob = file.slice((n - 1) * st.part_size, n * st.part_size)
  for (let attempt = 1; ; attempt++) {
    const res = await rawFetch(`/me/documents/uploads/${st.upload_id}/parts/${n}`, {
      method: 'PUT',
      body: blob,
      headers: { 'Content-Type': 'application/octet-stream' },
    })
    if (res.ok) return
    if (attempt >= PART_RETRIES || (res.status >= 400 && res.status < 500 && res.status !== 429)) {
      const body = await res.json().catch(() => ({}))
      throw new ApiError(res.status, body?.error?.code ?? 'upload_failed', body?.error?.message ?? 'Tải lên thất bại')
    }
    await new Promise((r) => setTimeout(r, 1000 * 2 ** attempt))
  }
}

export async function uploadFile(file: File, onProgress: (pct: number) => void): Promise<DocumentItem> {
  const st = await start(file)
  const todo = missingParts(st.total_parts, st.received_parts)
  let done = st.total_parts - todo.length
  onProgress(Math.round((100 * done) / st.total_parts))
  const queue = [...todo]
  await Promise.all(
    Array.from({ length: Math.min(CONCURRENCY, queue.length) }, async () => {
      for (let n = queue.shift(); n !== undefined; n = queue.shift()) {
        await sendPart(st, file, n)
        done += 1
        onProgress(Math.round((100 * done) / st.total_parts))
      }
    }),
  )
  const doc = await post<DocumentItem>(`/me/documents/uploads/${st.upload_id}/complete`)
  localStorage.removeItem(fileKey(file))
  return doc
}
