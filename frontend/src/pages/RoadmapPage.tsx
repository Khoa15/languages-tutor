import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { ErrorText, Card } from '../components/ui'
import { api } from '../lib/api'
import { ACTIVITY_LABEL, useRoadmap } from '../lib/roadmap'
import type { Roadmap, RoadmapStep, VersionSummary } from '../lib/types'

const STATUS_STYLE: Record<RoadmapStep['status'], string> = {
  done: 'bg-emerald-500 border-emerald-500',
  in_progress: 'bg-amber-400 border-amber-400',
  todo: 'bg-white border-slate-300',
}

const TRIGGER_LABEL: Record<string, string> = {
  initial: 'Lập lần đầu',
  feedback: 'Theo góp ý',
  progress: 'Theo tiến độ',
  profile: 'Hồ sơ thay đổi',
}

function stepKey(s: RoadmapStep) {
  return `${s.activity}|${s.topic}|${s.level}`
}

function diff(current: Roadmap, other: Roadmap) {
  const a = new Set(current.milestones.flatMap((m) => m.steps.map(stepKey)))
  const b = new Set(other.milestones.flatMap((m) => m.steps.map(stepKey)))
  return { added: [...a].filter((k) => !b.has(k)).length, removed: [...b].filter((k) => !a.has(k)).length }
}

export function RoadmapPage() {
  const snap = useRoadmap()
  const history = useQuery({
    queryKey: ['roadmap', 'en', 'history', snap.data?.version],
    queryFn: () => api<VersionSummary[]>('/me/roadmaps/en/history'),
    enabled: !!snap.data?.roadmap,
  })
  const [compare, setCompare] = useState<number | null>(null)
  const other = useQuery({
    queryKey: ['roadmap', 'en', 'version', compare],
    queryFn: () => api<Roadmap>(`/me/roadmaps/en/versions/${compare}`),
    enabled: compare !== null,
  })

  if (snap.isLoading) return <p className="p-8">Đang tải…</p>
  const data = snap.data
  if (!data) return <ErrorText error={snap.error} />
  const rm = data.roadmap
  const steps = rm?.milestones.flatMap((m) => m.steps) ?? []
  const done = steps.filter((s) => s.status === 'done').length

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-8">
      <div className="flex items-end justify-between">
        <h1 className="text-2xl font-semibold">Roadmap</h1>
        {rm && (
          <span className="text-sm text-slate-500">
            Phiên bản {rm.version} · {done}/{steps.length} bước
          </span>
        )}
      </div>
      {data.status === 'pending' && (
        <div className="rounded-md bg-indigo-50 p-3 text-sm text-indigo-800">
          Planner đang {rm ? 'điều chỉnh' : 'lập'} roadmap. Bạn vẫn có thể học với Tutor trong lúc chờ.
        </div>
      )}
      {data.status === 'failed' && (
        <div className="rounded-md bg-amber-50 p-3 text-sm text-amber-800">
          Planner gặp lỗi{rm ? ', đang hiển thị bản đã lưu' : ''}. {data.error}
        </div>
      )}
      {!rm && data.status === 'none' && <p className="text-slate-500">Bạn chưa có roadmap. Hoàn tất onboarding để bắt đầu.</p>}
      {rm && (
        <>
          <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuenow={done} aria-valuemax={steps.length}>
            <div className="h-full bg-emerald-500" style={{ width: `${steps.length ? (100 * done) / steps.length : 0}%` }} />
          </div>
          <Card title={rm.reason}>
            <p className="text-sm text-slate-600">{rm.rationale}</p>
          </Card>
          <ol className="relative space-y-6 border-l-2 border-indigo-200 pl-6">
            {rm.milestones.map((m) => (
              <li key={m.id}>
                <div className="absolute -left-[9px] mt-1 h-4 w-4 rounded-full border-2 border-indigo-400 bg-white" />
                <div className="flex flex-wrap items-baseline gap-x-3">
                  <h2 className="font-semibold">{m.title}</h2>
                  <span className="text-xs text-slate-500">
                    Mục tiêu {m.target_level}
                    {m.due_date && ` · hạn ${m.due_date}`}
                  </span>
                </div>
                {m.criteria && <p className="mt-1 text-xs text-slate-500">{m.criteria}</p>}
                <ul className="mt-3 space-y-2">
                  {m.steps.map((s) => (
                    <li
                      key={s.id}
                      className={`flex items-start gap-3 rounded-md border p-3 text-sm ${data.next_step?.id === s.id ? 'border-indigo-400 bg-indigo-50' : 'border-slate-200 bg-white'}`}
                    >
                      <span className={`mt-1 h-3 w-3 shrink-0 rounded-full border-2 ${STATUS_STYLE[s.status]}`} aria-label={s.status} />
                      <div>
                        <div className="font-medium">
                          {ACTIVITY_LABEL[s.activity]}: {s.topic}{' '}
                          <span className="text-xs font-normal text-slate-500">
                            {s.skill} · {s.level}
                            {s.scenario && ` · ${s.scenario}`}
                          </span>
                        </div>
                        <div className="text-xs text-slate-500">{s.objectives.join(' · ')}</div>
                      </div>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ol>
          <Card title="Lịch sử phiên bản">
            <ul className="divide-y text-sm">
              {history.data?.map((v) => (
                <li key={v.version} className="flex items-start justify-between gap-4 py-2">
                  <div>
                    <div className="font-medium">
                      v{v.version} · {TRIGGER_LABEL[v.trigger] ?? v.trigger} ·{' '}
                      <span className="font-normal text-slate-500">{new Date(v.created_at).toLocaleString('vi-VN')}</span>
                    </div>
                    <div className="text-slate-600">{v.reason}</div>
                  </div>
                  {v.version !== rm.version && (
                    <button className="shrink-0 text-indigo-600 hover:underline" onClick={() => setCompare(v.version)}>
                      So sánh
                    </button>
                  )}
                </li>
              ))}
            </ul>
            <ErrorText error={history.error} />
            {other.data && (
              <p className="mt-3 rounded-md bg-slate-50 p-3 text-sm">
                So với v{other.data.version}: bản hiện hành thêm {diff(rm, other.data).added} bước, bỏ{' '}
                {diff(rm, other.data).removed} bước.
              </p>
            )}
          </Card>
          <p className="text-center text-xs text-slate-400">Roadmap chỉ để xem. Muốn điều chỉnh, hãy nói với Tutor.</p>
        </>
      )}
    </div>
  )
}
