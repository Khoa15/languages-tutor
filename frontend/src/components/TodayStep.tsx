import { ACTIVITY_LABEL, useRoadmap } from '../lib/roadmap'

export function TodayStep() {
  const { data } = useRoadmap()
  return (
    <aside className="hidden w-64 shrink-0 border-l border-slate-200 bg-white p-4 text-sm lg:block" aria-label="Bước hôm nay">
      <h2 className="mb-3 font-semibold">Bước hôm nay</h2>
      {!data || data.status === 'none' ? (
        <p className="text-slate-500">Chưa có roadmap.</p>
      ) : data.status === 'pending' && !data.roadmap ? (
        <p className="text-slate-500">Planner đang lập roadmap cho bạn… Bạn vẫn có thể học với Tutor.</p>
      ) : data.next_step ? (
        <div className="space-y-2">
          <div className="text-xs uppercase tracking-wide text-indigo-600">
            {ACTIVITY_LABEL[data.next_step.activity]} · {data.next_step.level}
          </div>
          <div className="font-medium">{data.next_step.topic}</div>
          <ul className="ml-4 list-disc text-slate-600">
            {data.next_step.objectives.map((o) => (
              <li key={o}>{o}</li>
            ))}
          </ul>
          {data.status === 'failed' && <p className="text-amber-600">Planner gặp lỗi, đang dùng bản đã lưu.</p>}
        </div>
      ) : (
        <p className="text-slate-500">Bạn đã hoàn thành roadmap!</p>
      )}
      <p className="mt-4 text-xs text-slate-400">Muốn đổi lộ trình? Hãy nói với Tutor.</p>
    </aside>
  )
}
