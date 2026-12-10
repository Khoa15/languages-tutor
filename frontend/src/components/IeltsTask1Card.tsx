import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, post } from '../lib/api'
import type { IeltsTask1Card as Task1, Task1Criterion, Task1Submission } from '../lib/types'
import { IeltsChart } from './IeltsChart'
import { Button, ErrorText } from './ui'

export const CRITERIA: { key: Task1Criterion; label: string }[] = [
  { key: 'task_achievement', label: 'Task Achievement' },
  { key: 'coherence_cohesion', label: 'Coherence & Cohesion' },
  { key: 'lexical_resource', label: 'Lexical Resource' },
  { key: 'grammatical_range_accuracy', label: 'Grammatical Range & Accuracy' },
]

const CHART_LABEL: Record<string, string> = {
  line: 'Line graph',
  bar: 'Bar chart',
  pie: 'Pie chart',
  table: 'Table',
  mixed: 'Bar + line',
  process: 'Process',
  map: 'Maps',
}

export function countWords(text: string): number {
  return (text.match(/[A-Za-z0-9]+(?:['’.,-][A-Za-z0-9]+)*/g) ?? []).length
}

function Result({ sub }: { sub: Task1Submission }) {
  return (
    <div className="mt-3 space-y-3 rounded-md bg-white p-3" data-testid="task1-result">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <span className="text-sm text-slate-600">Band ước lượng</span>
        <span className="text-2xl font-bold text-slate-900">{sub.overall.toFixed(1)}</span>
        <span className="text-xs text-slate-500">
          {sub.word_count} từ · {sub.method === 'llm' ? 'chấm bởi AI theo 4 tiêu chí' : 'chấm ước lượng bằng quy tắc (chưa có AI)'}
        </span>
      </div>
      <dl className="grid gap-2 sm:grid-cols-2">
        {CRITERIA.map((c) => (
          <div key={c.key} className="rounded-md border border-slate-200 p-2">
            <dt className="flex justify-between text-xs font-semibold text-slate-700">
              {c.label}
              <span className="text-sm text-slate-900">{sub.scores[c.key]}</span>
            </dt>
            <dd className="mt-1 text-xs text-slate-600">{sub.feedback[c.key]}</dd>
          </div>
        ))}
      </dl>
      {!sub.overview_present && (
        <p className="text-xs font-medium text-rose-700">⚠ Thiếu câu tổng quan (Overall, …): bắt buộc để đạt band 6 trở lên.</p>
      )}
      {(sub.inaccurate_figures?.length || sub.figures.unmatched.length) > 0 && (
        <div className="text-xs">
          <div className="font-semibold text-rose-700">Số liệu chưa khớp biểu đồ</div>
          <ul className="ml-5 list-disc">
            {(sub.inaccurate_figures?.length ? sub.inaccurate_figures : sub.figures.unmatched).map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </div>
      )}
      {sub.missed_features.length > 0 && (
        <div className="text-xs">
          <div className="font-semibold">Đặc điểm chính còn thiếu</div>
          <ul className="ml-5 list-disc">
            {sub.missed_features.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </div>
      )}
      {sub.model_overview && (
        <p className="text-xs">
          <span className="font-semibold">Overview mẫu: </span>
          <i>{sub.model_overview}</i>
        </p>
      )}
      {!!sub.improvements?.length && (
        <div className="text-xs">
          <div className="font-semibold">Câu viết lại hay hơn</div>
          <ul className="ml-5 list-disc">
            {sub.improvements.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

export function IeltsTask1Card({ card, onAnswered }: { card: Task1; onAnswered?: () => void }) {
  // The card saved in the chat is a snapshot: fetch the latest submission of this task.
  const live = useQuery({ queryKey: ['ielts-task1', card.id], queryFn: () => api<Task1>(`/ielts/task1/${card.id}`) })
  const [state, setState] = useState<Task1 | null>(null)
  const current = state ?? live.data ?? card
  const [essay, setEssay] = useState('')
  const [writing, setWriting] = useState(false)
  const submit = useMutation({
    mutationFn: () => post<Task1>(`/ielts/task1/${card.id}/submissions`, { essay }),
    onSuccess: (t) => {
      setState(t)
      setWriting(false)
      onAnswered?.()
    },
  })
  const words = countWords(essay)
  const sub = current.submission
  const showEditor = !sub || writing
  return (
    <div className="w-full rounded-lg border border-sky-200 bg-sky-50/60 p-4 text-sm" data-testid="ielts-task1-card">
      <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-sky-700">
        IELTS Writing Task 1 · {CHART_LABEL[current.chart_type] ?? current.chart_type} · {current.time_minutes} phút
      </div>
      <div className="mb-3 whitespace-pre-line font-medium">{current.prompt}</div>
      <IeltsChart spec={current.spec} />
      {sub && <Result sub={sub} />}
      {showEditor ? (
        <div className="mt-3">
          <textarea
            className="h-48 w-full rounded-md border border-slate-300 p-2 font-serif text-[15px] leading-relaxed"
            value={essay}
            onChange={(e) => setEssay(e.target.value)}
            placeholder="Write your answer here (at least 150 words)…"
            aria-label="Bài viết Task 1"
          />
          <div className="mt-1 flex items-center justify-between">
            <span className={`text-xs ${words < current.min_words ? 'text-amber-700' : 'text-emerald-700'}`}>
              {words} / {current.min_words} từ
            </span>
            <Button onClick={() => submit.mutate()} disabled={submit.isPending || words < 20}>
              {submit.isPending ? 'Đang chấm…' : 'Nộp bài để chấm'}
            </Button>
          </div>
        </div>
      ) : (
        <Button variant="secondary" className="mt-3" onClick={() => setWriting(true)}>
          Viết lại bài khác
        </Button>
      )}
      <ErrorText error={submit.error} />
    </div>
  )
}
