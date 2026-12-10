import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { API_BASE } from './api'

export interface Toast {
  id: number
  text: string
}

/** Subscribe to /api/v1/events (SSE pushed through Postgres LISTEN/NOTIFY) and refresh caches. */
export function useUserEvents() {
  const qc = useQueryClient()
  const [toasts, setToasts] = useState<Toast[]>([])
  useEffect(() => {
    if (typeof EventSource === 'undefined') return
    const es = new EventSource(`${API_BASE}/events`, { withCredentials: true })
    const push = (text: string) => {
      const id = Date.now() + Math.random()
      setToasts((t) => [...t, { id, text }])
      setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 6000)
    }
    es.addEventListener('roadmap_updated', () => {
      qc.invalidateQueries({ queryKey: ['roadmap'] })
      push('Roadmap của bạn vừa được cập nhật.')
    })
    es.addEventListener('roadmap_failed', () => {
      qc.invalidateQueries({ queryKey: ['roadmap'] })
      push('Planner chưa lập được roadmap, đang dùng bản đã lưu.')
    })
    es.addEventListener('feedback_dismissed', (e) => {
      const reason = JSON.parse((e as MessageEvent).data)?.reason
      push(`Planner giữ nguyên roadmap${reason ? `: ${reason}` : '.'}`)
    })
    es.addEventListener('document_status', () => {
      qc.invalidateQueries({ queryKey: ['documents'] })
      qc.invalidateQueries({ queryKey: ['documents-quality'] })
    })
    return () => es.close()
  }, [qc])
  return toasts
}
