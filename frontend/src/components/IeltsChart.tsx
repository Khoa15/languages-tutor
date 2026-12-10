import { useState, type MouseEvent, type ReactNode } from 'react'
import type { ChartSpec } from '../lib/types'

// Categorical palette (fixed order, never cycled past 8: the backend caps series at 6, slices at 8).
export const SERIES_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']
const INK = '#191919'
const INK_2 = '#666666'
const GRID = '#e5e7eb'
const SURFACE = '#ffffff'

const W = 560
const H = 300
const M = { top: 14, right: 16, bottom: 46, left: 52 }

export function fmtNum(v: number | null | undefined, unit = ''): string {
  if (v === null || v === undefined) return '–'
  const s = Number.isInteger(v) ? String(v) : String(Math.round(v * 10) / 10)
  return unit === '%' ? `${s}%` : s
}

/** Round axis ticks (1, 2, 2.5, 5 x 10^n). */
export function niceTicks(min: number, max: number, count = 5): number[] {
  if (max === min) max = min + 1
  const raw = (max - min) / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw) ?? 10 * mag
  const lo = Math.floor(min / step) * step
  const hi = Math.ceil(max / step) * step
  const out: number[] = []
  for (let v = lo; v <= hi + step / 2; v += step) out.push(Math.round(v * 1e6) / 1e6)
  return out
}

interface Tip {
  x: number
  y: number
  w: number
  content: ReactNode
}

function useTip() {
  const [tip, setTip] = useState<Tip | null>(null)
  const show = (e: MouseEvent, content: ReactNode) => {
    const box = (e.currentTarget as Element).closest('[data-chart-root]')?.getBoundingClientRect()
    if (!box) return
    setTip({ x: e.clientX - box.left, y: e.clientY - box.top, w: box.width, content })
  }
  const node = tip ? (
    <div
      role="tooltip"
      className="pointer-events-none absolute z-10 rounded-md border border-slate-200 bg-white px-2 py-1 text-xs shadow-md"
      style={{ left: Math.max(0, Math.min(tip.x + 12, tip.w - 160)), top: Math.max(tip.y - 10, 0) }}
    >
      {tip.content}
    </div>
  ) : null
  return { show, hide: () => setTip(null), node }
}

function Legend({ items }: { items: { name: string; color: string; mark?: 'line' | 'bar' | null }[] }) {
  if (items.length < 2) return null
  return (
    <ul className="mt-1 flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs" style={{ color: INK }}>
      {items.map((it) => (
        <li key={it.name} className="flex items-center gap-1.5">
          {it.mark === 'line' ? (
            <svg width="18" height="8" aria-hidden>
              <line x1="0" y1="4" x2="18" y2="4" stroke={it.color} strokeWidth="2" />
              <circle cx="9" cy="4" r="3" fill={it.color} stroke={SURFACE} strokeWidth="1.5" />
            </svg>
          ) : (
            <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: it.color }} aria-hidden />
          )}
          {it.name}
        </li>
      ))}
    </ul>
  )
}

/** Line graph, grouped or stacked bar chart, and mixed bar + line chart (one shared y-axis). */
function CartesianChart({ spec }: { spec: ChartSpec }) {
  const tip = useTip()
  const cats = spec.categories
  const n = cats.length
  const isBar = (s: ChartSpec['series'][number]) =>
    spec.chart_type === 'bar' || (spec.chart_type === 'mixed' && s.mark === 'bar')
  const bars = spec.series.filter(isBar)
  const lines = spec.series.filter((s) => !isBar(s))
  const stacked = spec.chart_type === 'bar' && spec.stacked
  const totals = cats.map((_, i) => bars.reduce((a, s) => a + s.values[i], 0))
  const all = spec.series.flatMap((s) => s.values)
  const maxV = Math.max(...(stacked ? totals : all), 0)
  const minV = Math.min(...all, 0)
  const ticks = niceTicks(minV, maxV)
  const y0 = ticks[0]
  const y1 = ticks[ticks.length - 1]
  const pw = W - M.left - M.right
  const ph = H - M.top - M.bottom
  const band = pw / n
  const x = (i: number) => M.left + band * i + band / 2
  const y = (v: number) => M.top + ph - ((v - y0) / (y1 - y0)) * ph
  const color = (name: string) => SERIES_COLORS[spec.series.findIndex((s) => s.name === name)]
  const groupW = Math.min(band * 0.72, 28 * Math.max(1, stacked ? 1 : bars.length))
  const barW = stacked ? groupW : (groupW - 2 * (bars.length - 1)) / Math.max(1, bars.length)
  const step = n > 10 ? 2 : 1
  const u = spec.unit

  return (
    <div className="relative" data-chart-root>
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label={spec.title}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? '#9ca3af' : GRID} />
            <text x={M.left - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill={INK_2}>
              {fmtNum(t, u)}
            </text>
          </g>
        ))}
        {cats.map((c, i) =>
          i % step === 0 ? (
            <text key={c} x={x(i)} y={H - M.bottom + 16} textAnchor="middle" fontSize="11" fill={INK_2}>
              {c}
            </text>
          ) : null,
        )}
        {spec.x_label && (
          <text x={M.left + pw / 2} y={H - 6} textAnchor="middle" fontSize="11" fill={INK_2}>
            {spec.x_label}
          </text>
        )}
        {spec.y_label && (
          <text transform={`translate(12 ${M.top + ph / 2}) rotate(-90)`} textAnchor="middle" fontSize="11" fill={INK_2}>
            {spec.y_label}
          </text>
        )}
        {cats.map((_, i) => {
          let acc = 0
          return bars.map((s, k) => {
            const v = s.values[i]
            let top: number
            let bottom: number
            let left: number
            if (stacked) {
              bottom = y(acc)
              acc += v
              top = y(acc)
              left = x(i) - groupW / 2
              if (k > 0) bottom -= 2 // 2px surface gap between stacked segments
            } else {
              top = y(Math.max(v, 0))
              bottom = y(Math.min(v, 0))
              left = x(i) - groupW / 2 + k * (barW + 2)
            }
            const h = Math.max(0, bottom - top)
            const r = Math.min(4, barW / 2, h)
            return (
              <path
                key={`${s.name}-${i}`}
                d={`M${left},${bottom} V${top + r} Q${left},${top} ${left + r},${top} H${left + barW - r} Q${left + barW},${top} ${left + barW},${top + r} V${bottom} Z`}
                fill={color(s.name)}
              />
            )
          })
        })}
        {lines.map((s) => (
          <g key={s.name}>
            <polyline
              points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}
              fill="none"
              stroke={color(s.name)}
              strokeWidth="2"
              strokeLinejoin="round"
            />
            {s.values.map((v, i) => (
              <circle key={i} cx={x(i)} cy={y(v)} r="4" fill={color(s.name)} stroke={SURFACE} strokeWidth="2" />
            ))}
          </g>
        ))}
        {/* hover columns: one tooltip lists every series at that category */}
        {cats.map((c, i) => (
          <rect
            key={`hit-${c}`}
            x={M.left + band * i}
            y={M.top}
            width={band}
            height={ph}
            fill="transparent"
            onMouseMove={(e) =>
              tip.show(
                e,
                <div>
                  <div className="font-semibold">{c}</div>
                  {spec.series.map((s) => (
                    <div key={s.name}>
                      {s.name}: <b>{fmtNum(s.values[i], u)}</b>
                      {u && u !== '%' ? ` ${u}` : ''}
                    </div>
                  ))}
                  {stacked && <div className="text-slate-500">Total: {fmtNum(totals[i], u)}</div>}
                </div>,
              )
            }
            onMouseLeave={tip.hide}
          />
        ))}
      </svg>
      {tip.node}
      <Legend items={spec.series.map((s) => ({ name: s.name, color: color(s.name), mark: isBar(s) ? 'bar' : 'line' }))} />
    </div>
  )
}

function arc(cx: number, cy: number, r: number, a0: number, a1: number): string {
  if (a1 - a0 >= Math.PI * 2 - 1e-6) {
    return `M${cx - r},${cy} A${r},${r} 0 1 1 ${cx + r},${cy} A${r},${r} 0 1 1 ${cx - r},${cy} Z`
  }
  const p = (a: number) => `${cx + r * Math.sin(a)},${cy - r * Math.cos(a)}`
  return `M${cx},${cy} L${p(a0)} A${r},${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${p(a1)} Z`
}

function PieCharts({ spec }: { spec: ChartSpec }) {
  const tip = useTip()
  const pies = spec.series
  const size = 200
  const r = 82
  const u = spec.unit
  return (
    <div className="relative" data-chart-root>
      <div className="flex flex-wrap justify-center gap-4">
        {pies.map((s) => {
          const total = s.values.reduce((a, b) => a + b, 0) || 1
          let a = 0
          return (
            <figure key={s.name} className="min-w-[140px] max-w-[220px] flex-1 text-center">
              <svg viewBox={`0 0 ${size} ${size}`} className="h-auto w-full" role="img" aria-label={`${spec.title}: ${s.name}`}>
                {s.values.map((v, i) => {
                  const a0 = a
                  a += (v / total) * Math.PI * 2
                  const mid = (a0 + a) / 2
                  const share = v / total
                  return (
                    <g key={spec.categories[i]}>
                      <path
                        d={arc(size / 2, size / 2, r, a0, a)}
                        fill={SERIES_COLORS[i]}
                        stroke={SURFACE}
                        strokeWidth="2"
                        onMouseMove={(e) =>
                          tip.show(
                            e,
                            <span>
                              {s.name} · {spec.categories[i]}: <b>{fmtNum(v, u)}</b>
                            </span>,
                          )
                        }
                        onMouseLeave={tip.hide}
                      />
                      {share >= 0.06 && (
                        <text
                          x={size / 2 + r * 0.66 * Math.sin(mid)}
                          y={size / 2 - r * 0.66 * Math.cos(mid) + 4}
                          textAnchor="middle"
                          fontSize="11"
                          fontWeight="600"
                          fill={INK}
                          pointerEvents="none"
                        >
                          {fmtNum(v, u)}
                        </text>
                      )}
                    </g>
                  )
                })}
              </svg>
              <figcaption className="text-sm font-medium" style={{ color: INK }}>
                {s.name}
              </figcaption>
            </figure>
          )
        })}
      </div>
      {tip.node}
      <Legend items={spec.categories.map((c, i) => ({ name: c, color: SERIES_COLORS[i] }))} />
    </div>
  )
}

export function DataTable({ spec }: { spec: ChartSpec }) {
  const u = spec.unit
  const columns = spec.table ? spec.table.columns : spec.categories
  const rows = spec.table ? spec.table.rows : spec.series.map((s) => ({ label: s.name, values: s.values }))
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="bg-slate-100">
            <th className="border border-slate-300 px-2 py-1 text-left">{spec.unit && spec.unit !== '%' ? `(${spec.unit})` : ''}</th>
            {columns.map((c) => (
              <th key={c} className="border border-slate-300 px-2 py-1 text-right">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label}>
              <th className="border border-slate-300 px-2 py-1 text-left font-medium">{r.label}</th>
              {r.values.map((v, i) => (
                <td key={i} className="border border-slate-300 px-2 py-1 text-right tabular-nums">
                  {fmtNum(v, u)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ProcessDiagram({ spec }: { spec: ChartSpec }) {
  return (
    <div>
      <ol className="flex flex-wrap items-stretch gap-y-3 text-sm" aria-label={spec.title}>
        {spec.stages.map((st, i) => (
          <li key={i} className="flex items-center">
            <div className="w-36 rounded-lg border border-slate-300 bg-slate-50 p-2">
              <div className="flex items-center gap-1.5 font-semibold">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-xs text-white">
                  {i + 1}
                </span>
                {st.label}
              </div>
              {st.detail && <p className="mt-1 text-xs text-slate-600">{st.detail}</p>}
            </div>
            {i < spec.stages.length - 1 && (
              <span className="px-1 text-lg text-slate-400" aria-hidden>
                →
              </span>
            )}
          </li>
        ))}
      </ol>
      {spec.cyclic && <p className="mt-2 text-xs text-slate-600">↻ Quy trình lặp lại: bước cuối quay về bước 1.</p>}
    </div>
  )
}

const MAP_FILL: Record<string, string> = {
  green: '#b7dfae',
  water: '#a9d1f5',
  road: '#d1d5db',
  building: '#e2cfae',
  housing: '#f5c49b',
  facility: '#d4c7ef',
  other: '#e5e7eb',
}

function Maps({ spec }: { spec: ChartSpec }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {spec.maps.map((m) => (
        <figure key={m.label}>
          <svg viewBox="0 0 100 100" className="h-auto w-full rounded-md border border-slate-300 bg-[#f8faf5]" role="img"
            aria-label={`${spec.title}: ${m.label}`}>
            {m.features.map((f) => (
              <g key={f.name}>
                <rect x={f.x} y={f.y} width={f.w} height={f.h} rx={f.kind === 'road' || f.kind === 'water' ? 0 : 1.5}
                  fill={MAP_FILL[f.kind] ?? MAP_FILL.other} stroke="#ffffff" strokeWidth="0.6" />
                <text x={f.x + f.w / 2} y={f.y + f.h / 2 + 1.2} textAnchor="middle" fontSize={f.w < 14 ? 3.6 : 4.6}
                  fill={INK} transform={f.h > f.w * 2 ? `rotate(-90 ${f.x + f.w / 2} ${f.y + f.h / 2})` : undefined}>
                  {f.name}
                </text>
              </g>
            ))}
          </svg>
          <figcaption className="mt-1 text-center text-sm font-semibold">{m.label}</figcaption>
        </figure>
      ))}
    </div>
  )
}

/** Renders any Task 1 chart spec. Data charts can also be shown as a table (accessibility). */
export function IeltsChart({ spec }: { spec: ChartSpec }) {
  const [asTable, setAsTable] = useState(false)
  const canTable = spec.chart_type !== 'table' && spec.chart_type !== 'process' && spec.chart_type !== 'map'
  let body: ReactNode
  if (asTable || spec.chart_type === 'table') body = <DataTable spec={spec} />
  else if (spec.chart_type === 'pie') body = <PieCharts spec={spec} />
  else if (spec.chart_type === 'process') body = <ProcessDiagram spec={spec} />
  else if (spec.chart_type === 'map') body = <Maps spec={spec} />
  else body = <CartesianChart spec={spec} />
  return (
    <figure className="rounded-md border border-slate-200 bg-white p-3" data-testid={`chart-${spec.chart_type}`}>
      <figcaption className="mb-2 text-center text-sm font-semibold" style={{ color: INK }}>
        {spec.title}
      </figcaption>
      {body}
      <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
        <span>{spec.note === 'Fictional data for practice' ? 'Số liệu giả lập để luyện tập' : spec.note}</span>
        {canTable && (
          <button type="button" className="underline" onClick={() => setAsTable((v) => !v)}>
            {asTable ? 'Xem biểu đồ' : 'Xem dạng bảng'}
          </button>
        )}
      </div>
    </figure>
  )
}
