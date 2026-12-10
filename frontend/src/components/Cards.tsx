import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { post } from '../lib/api'
import type { Card, ConversationCard as Conv, QuestionCard as Question } from '../lib/types'
import { IeltsTask1Card } from './IeltsTask1Card'
import { Button, ErrorText } from './ui'

const SCENARIO_LABEL: Record<string, string> = {
  interview: 'Phỏng vấn',
  meeting: 'Cuộc họp',
  pitch: 'Trình bày ý tưởng',
  free: 'Hội thoại tự do',
}

export function ConversationCard({ card }: { card: Conv }) {
  const [state, setState] = useState(card)
  const finish = useMutation({
    mutationFn: () => post<Conv>(`/conversations/${card.id}/finish`),
    onSuccess: setState,
  })
  return (
    <div className="rounded-lg border border-indigo-200 bg-indigo-50/60 p-4 text-sm">
      <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-indigo-600">
        Nhập vai · {SCENARIO_LABEL[state.scenario] ?? state.scenario} · {state.level}
      </div>
      <h3 className="mb-2 font-semibold">{state.title}</h3>
      <p className="mb-2 text-slate-600">{state.setting}</p>
      <p>
        Bạn: <b>{state.your_role}</b> · Tutor: <b>{state.tutor_role}</b>
      </p>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        <div>
          <div className="font-medium">Mục tiêu</div>
          <ul className="ml-5 list-disc">
            {state.goals.map((g) => (
              <li key={g}>{g}</li>
            ))}
          </ul>
        </div>
        <div>
          <div className="font-medium">Cụm từ chính</div>
          <ul className="ml-5 list-disc">
            {state.key_phrases.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      </div>
      <p className="mt-3 italic">“{state.opening_line}”</p>
      {state.status === 'finished' ? (
        <p className="mt-3 rounded-md bg-white p-3">{state.summary}</p>
      ) : (
        <Button variant="secondary" className="mt-3" onClick={() => finish.mutate()} disabled={finish.isPending}>
          Kết thúc và nhận xét
        </Button>
      )}
      <ErrorText error={finish.error} />
    </div>
  )
}

export function QuestionCard({ card, onAnswered }: { card: Question; onAnswered?: () => void }) {
  const [state, setState] = useState(card)
  const [choice, setChoice] = useState<number | null>(null)
  const [text, setText] = useState('')
  const answer = useMutation({
    mutationFn: () => post<Question>(`/questions/${card.id}/answers`, { answer: state.type === 'mcq' ? choice : text }),
    onSuccess: (q) => {
      setState(q)
      onAnswered?.()
    },
  })
  const done = state.result !== null
  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-4 text-sm">
      <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-amber-700">
        Câu hỏi · {state.skill} · {state.level}
      </div>
      <p className="mb-3 font-medium">{state.prompt}</p>
      {state.type === 'mcq' && state.options ? (
        <div className="space-y-1" role="radiogroup">
          {state.options.map((o, i) => (
            <label key={i} className="flex items-center gap-2">
              <input type="radio" disabled={done} checked={choice === i} onChange={() => setChoice(i)} />
              {o}
            </label>
          ))}
        </div>
      ) : (
        <input
          className="w-full rounded-md border border-slate-300 px-2 py-1"
          disabled={done}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Your answer…"
        />
      )}
      {done ? (
        <p className={`mt-3 font-medium ${state.result!.correct ? 'text-emerald-700' : 'text-rose-700'}`}>
          {state.result!.correct ? '✓ Chính xác!' : '✗ Chưa đúng.'} {state.result!.feedback}
          {!state.result!.correct && state.result!.correct_answer && (
            <span className="block font-normal">Đáp án: {state.result!.correct_answer}</span>
          )}
        </p>
      ) : (
        <Button
          className="mt-3"
          onClick={() => answer.mutate()}
          disabled={answer.isPending || (state.type === 'mcq' ? choice === null : !text.trim())}
        >
          Trả lời
        </Button>
      )}
      <ErrorText error={answer.error} />
    </div>
  )
}

export function CardView({ card, onAnswered }: { card: Card; onAnswered?: () => void }) {
  if (card.kind === 'ielts_task1') return <IeltsTask1Card card={card} onAnswered={onAnswered} />
  return card.kind === 'conversation' ? <ConversationCard card={card} /> : <QuestionCard card={card} onAnswered={onAnswered} />
}
