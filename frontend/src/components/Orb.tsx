import { useEffect, useRef } from 'react'
import type { OrbState } from '../lib/types'

const COLORS: Record<OrbState, [string, string]> = {
  idle: ['#c7d2fe', '#6366f1'],
  listening: ['#a7f3d0', '#10b981'],
  thinking: ['#fde68a', '#f59e0b'],
  speaking: ['#bfdbfe', '#3b82f6'],
  interrupted: ['#e9d5ff', '#a855f7'],
  error: ['#fecdd3', '#e11d48'],
}

const LABELS: Record<OrbState, string> = {
  idle: 'Sẵn sàng',
  listening: 'Đang nghe',
  thinking: 'Đang suy nghĩ',
  speaking: 'Đang nói',
  interrupted: 'Đã ngắt lời',
  error: 'Có lỗi',
}

/** 2D Orb (MVP). `level` is an audio level 0..1 (from a Web Audio AnalyserNode in voice mode). */
export function Orb({ state, level = 0, size = 120 }: { state: OrbState; level?: number; size?: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const levelRef = useRef(level)
  levelRef.current = level

  useEffect(() => {
    const canvas = ref.current
    const ctx = canvas?.getContext('2d')
    if (!canvas || !ctx) return
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const dpr = window.devicePixelRatio || 1
    canvas.width = size * dpr
    canvas.height = size * dpr
    ctx.scale(dpr, dpr)
    let raf = 0
    const [inner, outer] = COLORS[state]
    const draw = (t: number) => {
      ctx.clearRect(0, 0, size, size)
      const base = size * 0.32
      const pulse = reduced
        ? 0
        : state === 'thinking'
          ? Math.sin(t / 250) * 0.06
          : state === 'idle'
            ? Math.sin(t / 900) * 0.03
            : levelRef.current * 0.35
      const r = base * (1 + pulse)
      const g = ctx.createRadialGradient(size / 2, size / 2, r * 0.1, size / 2, size / 2, r * 1.25)
      g.addColorStop(0, inner)
      g.addColorStop(1, outer)
      ctx.beginPath()
      ctx.arc(size / 2, size / 2, r, 0, Math.PI * 2)
      ctx.fillStyle = g
      ctx.fill()
      if (!reduced) raf = requestAnimationFrame(draw)
    }
    draw(0)
    if (!reduced) raf = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(raf)
  }, [state, size])

  return (
    <div className="flex flex-col items-center gap-2">
      <canvas ref={ref} style={{ width: size, height: size }} aria-hidden="true" />
      <span aria-live="polite" className="text-xs font-medium text-slate-500">
        {LABELS[state]}
      </span>
    </div>
  )
}
