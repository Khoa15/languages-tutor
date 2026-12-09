import { useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router'
import { Button, ErrorText, Field, Input } from '../components/ui'
import { ApiError, post } from '../lib/api'
import { useMe } from '../lib/auth'

const MESSAGES: Record<string, string> = {
  invalid_credentials: 'Email hoặc mật khẩu không đúng.',
  too_many_attempts: 'Bạn thử quá nhiều lần. Vui lòng đợi rồi thử lại.',
  weak_password: 'Mật khẩu cần ít nhất 10 ký tự và không quá phổ biến.',
  consent_required: 'Bạn cần đồng ý để dữ liệu được xử lý bởi nhà cung cấp AI.',
  email_unavailable: 'Không thể đăng ký với email này.',
}

export function LoginPage() {
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [consent, setConsent] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const qc = useQueryClient()
  const navigate = useNavigate()
  const me = useMe()

  if (me.data) return <Navigate to={me.data.onboarding_completed ? '/tutor' : '/onboarding'} replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      if (mode === 'login') await post('/auth/login', { email, password })
      else await post('/auth/register', { email, password, ai_consent: consent })
      await qc.invalidateQueries({ queryKey: ['me'] })
      navigate(mode === 'register' ? '/onboarding' : '/tutor')
    } catch (err) {
      setError(err instanceof ApiError ? (MESSAGES[err.code] ?? err.message) : 'Có lỗi xảy ra, thử lại sau.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-xl bg-white p-8 shadow">
        <h1 className="text-2xl font-semibold text-indigo-700">Languages Tutor</h1>
        <div className="flex gap-2" role="tablist">
          <Button type="button" variant={mode === 'login' ? 'primary' : 'ghost'} onClick={() => setMode('login')}>
            Đăng nhập
          </Button>
          <Button
            type="button"
            variant={mode === 'register' ? 'primary' : 'ghost'}
            onClick={() => setMode('register')}
          >
            Đăng ký
          </Button>
        </div>
        <Field label="Email">
          <Input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Mật khẩu" hint={mode === 'register' ? 'Ít nhất 10 ký tự' : undefined}>
          <Input
            type="password"
            required
            minLength={mode === 'register' ? 10 : 1}
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        {mode === 'register' && (
          <label className="flex items-start gap-2 text-sm text-slate-600">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-1" />
            <span>
              Tôi đồng ý để tin nhắn, giọng nói và tài liệu của tôi được gửi tới nhà cung cấp AI (OpenRouter, NVIDIA,
              OpenAI) chỉ để xử lý yêu cầu học tập, với tùy chọn không lưu dữ liệu.
            </span>
          </label>
        )}
        {error && <ErrorText error={error} />}
        <Button type="submit" className="w-full" disabled={busy || (mode === 'register' && !consent)}>
          {mode === 'login' ? 'Đăng nhập' : 'Tạo tài khoản'}
        </Button>
      </form>
    </div>
  )
}
