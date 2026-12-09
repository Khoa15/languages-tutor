import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { PlacementTest } from '../components/PlacementTest'
import { Button, Card, ErrorText, Field, Input, Select } from '../components/ui'
import { patch, post, put } from '../lib/api'
import { LEVEL_LABELS, LEVELS, type Level, type PlacementTest as Test } from '../lib/types'

export function OnboardingPage() {
  const [step, setStep] = useState<1 | 2>(1)
  const [level, setLevel] = useState<Level>('B1')
  const [interests, setInterests] = useState('')
  const [goal, setGoal] = useState('')
  const [deadline, setDeadline] = useState('')
  const [sessions, setSessions] = useState(3)
  const [result, setResult] = useState<Test | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const qc = useQueryClient()
  const navigate = useNavigate()

  async function saveBasics() {
    setBusy(true)
    setError(null)
    try {
      await put('/me/languages/en', { self_level: level })
      await patch('/me/profile', {
        interests: interests.split(',').map((s) => s.trim()).filter(Boolean),
        sessions_per_week: sessions,
      })
      if (goal.trim()) await post('/me/goals', { title: goal.trim(), deadline: deadline || null })
      setStep(2)
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  async function finish() {
    setBusy(true)
    try {
      await post('/me/onboarding/complete')
      await qc.invalidateQueries({ queryKey: ['me'] })
      navigate('/tutor')
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-xl space-y-6 p-8">
      <h1 className="text-2xl font-semibold">Chào mừng bạn đến với Languages Tutor</h1>
      {step === 1 && (
        <Card title="1. Giới thiệu về bạn">
          <div className="space-y-4">
            <Field label="Bạn tự đánh giá trình độ tiếng Anh">
              <Select value={level} onChange={(e) => setLevel(e.target.value as Level)}>
                {LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {LEVEL_LABELS[l]}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Mục tiêu" hint="Ví dụ: phỏng vấn xin việc bằng tiếng Anh">
              <Input value={goal} onChange={(e) => setGoal(e.target.value)} />
            </Field>
            <Field label="Hạn chót (không bắt buộc)">
              <Input type="date" value={deadline} onChange={(e) => setDeadline(e.target.value)} />
            </Field>
            <Field label="Sở thích" hint="Cách nhau bằng dấu phẩy: công nghệ, du lịch, bóng đá">
              <Input value={interests} onChange={(e) => setInterests(e.target.value)} />
            </Field>
            <Field label="Số buổi học mỗi tuần">
              <Input type="number" min={1} max={14} value={sessions} onChange={(e) => setSessions(+e.target.value)} />
            </Field>
            <ErrorText error={error} />
            <Button onClick={saveBasics} disabled={busy}>
              Tiếp tục
            </Button>
          </div>
        </Card>
      )}
      {step === 2 && (
        <Card title="2. Bài test xếp level (không bắt buộc)">
          {result ? (
            <p className="text-sm">
              Kết quả test: <b>{result.result_level}</b>. Level dùng để học: <b>{result.final_level}</b>.
            </p>
          ) : (
            <PlacementTest selfLevel={level} onDone={setResult} />
          )}
          <div className="mt-6 flex gap-2">
            <Button onClick={finish} disabled={busy}>
              {result ? 'Bắt đầu học' : 'Bỏ qua test, dùng level tự khai'}
            </Button>
          </div>
          <ErrorText error={error} />
        </Card>
      )}
    </div>
  )
}
