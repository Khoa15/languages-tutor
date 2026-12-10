import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { PlacementTest } from '../components/PlacementTest'
import { VisionSettingsCard } from '../components/VisionSettingsCard'
import { Button, Card, ErrorText, Field, Input, Select } from '../components/ui'
import { api, del, patch, post, put } from '../lib/api'
import { LEVEL_LABELS, LEVELS, type Goal, type Level, type Profile, type VoiceSettings } from '../lib/types'

const RETAKE_DAYS = 30

export function ProfilePage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const profile = useQuery({ queryKey: ['profile'], queryFn: () => api<Profile>('/me/profile') })
  const goals = useQuery({ queryKey: ['goals'], queryFn: () => api<Goal[]>('/me/goals') })
  const voice = useQuery({ queryKey: ['voice'], queryFn: () => api<VoiceSettings>('/me/voice-settings') })
  const [form, setForm] = useState({ display_name: '', interests: '', sessions_per_week: 3, minutes_per_session: 30 })
  const [newGoal, setNewGoal] = useState('')
  const [retake, setRetake] = useState(false)

  useEffect(() => {
    if (profile.data)
      setForm({
        display_name: profile.data.display_name ?? '',
        interests: profile.data.interests.join(', '),
        sessions_per_week: profile.data.sessions_per_week,
        minutes_per_session: profile.data.minutes_per_session,
      })
  }, [profile.data])

  const save = useMutation({
    mutationFn: () =>
      patch<Profile>('/me/profile', {
        ...form,
        interests: form.interests.split(',').map((s) => s.trim()).filter(Boolean),
      }),
    onSuccess: (p) => qc.setQueryData(['profile'], p),
  })
  const setLevel = useMutation({
    mutationFn: (l: Level) => put('/me/languages/en', { self_level: l }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['profile'] }),
  })
  const addGoal = useMutation({
    mutationFn: () => post('/me/goals', { title: newGoal }),
    onSuccess: () => {
      setNewGoal('')
      qc.invalidateQueries({ queryKey: ['goals'] })
    },
  })
  const removeGoal = useMutation({
    mutationFn: (id: string) => del(`/me/goals/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['goals'] }),
  })
  const saveVoice = useMutation({
    mutationFn: (v: VoiceSettings) => put<VoiceSettings>('/me/voice-settings', v),
    onSuccess: (v) => qc.setQueryData(['voice'], v),
  })
  const deleteAccount = useMutation({
    mutationFn: () => del('/me'),
    onSuccess: () => {
      qc.clear()
      navigate('/login')
    },
  })

  if (profile.isLoading) return <p className="p-8">Đang tải…</p>
  if (!profile.data) return <ErrorText error={profile.error} />
  const en = profile.data.languages.find((l) => l.code === 'en')
  const lastTest = profile.data.last_placement_test_at ? new Date(profile.data.last_placement_test_at) : null
  const canRetake = !lastTest || Date.now() - lastTest.getTime() > RETAKE_DAYS * 86400_000

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-8">
      <h1 className="text-2xl font-semibold">Hồ sơ</h1>
      <Card title="Thông tin cơ bản">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Tên hiển thị">
            <Input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
          </Field>
          <Field label="Sở thích (cách nhau bằng dấu phẩy)">
            <Input value={form.interests} onChange={(e) => setForm({ ...form, interests: e.target.value })} />
          </Field>
          <Field label="Số buổi mỗi tuần">
            <Input
              type="number"
              min={1}
              max={14}
              value={form.sessions_per_week}
              onChange={(e) => setForm({ ...form, sessions_per_week: +e.target.value })}
            />
          </Field>
          <Field label="Phút mỗi buổi">
            <Input
              type="number"
              min={5}
              max={240}
              value={form.minutes_per_session}
              onChange={(e) => setForm({ ...form, minutes_per_session: +e.target.value })}
            />
          </Field>
        </div>
        <div className="mt-4 flex items-center gap-3">
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            Lưu
          </Button>
          {save.isSuccess && <span className="text-sm text-emerald-600">Đã lưu</span>}
          <ErrorText error={save.error} />
        </div>
      </Card>

      <Card title="Trình độ tiếng Anh">
        <dl className="grid grid-cols-3 gap-4 text-sm">
          <div>
            <dt className="text-slate-500">Tự khai</dt>
            <dd>
              <Select value={en?.self_level ?? 'B1'} onChange={(e) => setLevel.mutate(e.target.value as Level)}>
                {LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {LEVEL_LABELS[l]}
                  </option>
                ))}
              </Select>
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Theo test</dt>
            <dd className="pt-2 font-medium">{en?.test_level ?? '—'}</dd>
          </div>
          <div>
            <dt className="text-slate-500">Đang dùng</dt>
            <dd className="pt-2 font-semibold text-indigo-700">{en?.level ?? '—'}</dd>
          </div>
        </dl>
        <div className="mt-4">
          {retake ? (
            <PlacementTest
              selfLevel={en?.self_level ?? 'B1'}
              onDone={() => qc.invalidateQueries({ queryKey: ['profile'] })}
            />
          ) : (
            <Button variant="secondary" disabled={!canRetake} onClick={() => setRetake(true)}>
              {canRetake ? 'Làm lại bài test' : `Làm lại test sau ${RETAKE_DAYS} ngày kể từ lần trước`}
            </Button>
          )}
        </div>
      </Card>

      <Card title="Mục tiêu">
        <ul className="mb-4 divide-y">
          {goals.data?.map((g) => (
            <li key={g.id} className="flex items-center justify-between py-2 text-sm">
              <span>
                {g.title} {g.deadline && <span className="text-slate-500">· hạn {g.deadline}</span>}
              </span>
              <Button variant="ghost" onClick={() => removeGoal.mutate(g.id)}>
                Xóa
              </Button>
            </li>
          ))}
        </ul>
        <div className="flex gap-2">
          <Input placeholder="Mục tiêu mới" value={newGoal} onChange={(e) => setNewGoal(e.target.value)} />
          <Button disabled={!newGoal.trim()} onClick={() => addGoal.mutate()}>
            Thêm
          </Button>
        </div>
      </Card>

      {voice.data && (
        <Card title="Giọng nói của Tutor">
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Giọng">
              <Select value={voice.data.voice} onChange={(e) => saveVoice.mutate({ ...voice.data!, voice: e.target.value })}>
                {['alloy', 'ash', 'coral', 'echo', 'fable', 'nova', 'onyx', 'sage', 'shimmer'].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </Select>
            </Field>
            <Field label={`Tốc độ: ${voice.data.speed.toFixed(1)}x`}>
              <input
                type="range"
                min={0.5}
                max={2}
                step={0.1}
                value={voice.data.speed}
                onChange={(e) => saveVoice.mutate({ ...voice.data!, speed: +e.target.value })}
                className="w-full"
              />
            </Field>
            <label className="flex items-center gap-2 pt-6 text-sm">
              <input
                type="checkbox"
                checked={voice.data.autoplay}
                onChange={(e) => saveVoice.mutate({ ...voice.data!, autoplay: e.target.checked })}
              />
              Tự phát âm thanh câu trả lời
            </label>
          </div>
        </Card>
      )}

      <VisionSettingsCard />

      <Card title="Tài khoản">
        <p className="mb-3 text-sm text-slate-600">
          Xóa tài khoản sẽ xóa vĩnh viễn hồ sơ, lịch sử chat, tài liệu và roadmap của bạn.
        </p>
        <Button
          variant="danger"
          onClick={() => {
            if (window.confirm('Xóa vĩnh viễn tài khoản và mọi dữ liệu?')) deleteAccount.mutate()
          }}
        >
          Xóa tài khoản
        </Button>
      </Card>
    </div>
  )
}
