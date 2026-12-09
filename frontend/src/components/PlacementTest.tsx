import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { post } from '../lib/api'
import type { Level, PlacementTest as Test } from '../lib/types'
import { Button, ErrorText } from './ui'

export function PlacementTest({ selfLevel, onDone }: { selfLevel: Level; onDone: (t: Test) => void }) {
  const [test, setTest] = useState<Test | null>(null)
  const [choice, setChoice] = useState<number | null>(null)
  const [text, setText] = useState('')

  const start = useMutation({
    mutationFn: () => post<Test>('/me/placement-tests', { language: 'en', self_level: selfLevel }),
    onSuccess: setTest,
  })
  const answer = useMutation({
    mutationFn: (value: number | string) =>
      post<Test>(`/me/placement-tests/${test!.id}/answers`, { index: test!.current_question!.index, answer: value }),
    onSuccess: (t) => {
      setChoice(null)
      setText('')
      setTest(t)
      if (t.status === 'completed') onDone(t)
    },
  })

  if (!test)
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600">
          5 câu hỏi thích ứng (ngữ pháp, từ vựng, đọc hiểu, viết ngắn), khoảng 5 phút. Câu sau khó hơn nếu bạn trả lời
          đúng.
        </p>
        <Button onClick={() => start.mutate()} disabled={start.isPending}>
          Bắt đầu bài test
        </Button>
        <ErrorText error={start.error} />
      </div>
    )

  const q = test.current_question
  if (!q)
    return (
      <p className="text-sm">
        Kết quả test: <b>{test.result_level}</b>. Level sử dụng: <b>{test.final_level}</b>.
      </p>
    )

  return (
    <div className="space-y-4">
      <div className="text-xs text-slate-500">
        Câu {q.index + 1}/{test.total}
      </div>
      {q.passage && <blockquote className="rounded-md bg-slate-50 p-3 text-sm italic">{q.passage}</blockquote>}
      <p className="font-medium">{q.prompt}</p>
      {q.type === 'mcq' ? (
        <div className="space-y-2" role="radiogroup">
          {q.options!.map((o, i) => (
            <label key={i} className="flex cursor-pointer items-center gap-2 rounded-md border p-2 text-sm hover:bg-slate-50">
              <input type="radio" name="opt" checked={choice === i} onChange={() => setChoice(i)} />
              {o}
            </label>
          ))}
        </div>
      ) : (
        <textarea
          className="h-32 w-full rounded-md border border-slate-300 p-2 text-sm"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Write your answer in English…"
        />
      )}
      <ErrorText error={answer.error} />
      <Button
        disabled={answer.isPending || (q.type === 'mcq' ? choice === null : text.trim().length === 0)}
        onClick={() => answer.mutate(q.type === 'mcq' ? choice! : text)}
      >
        {answer.isPending ? 'Đang chấm…' : 'Trả lời'}
      </Button>
    </div>
  )
}
