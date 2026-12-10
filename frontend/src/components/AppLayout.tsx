import { useQueryClient } from '@tanstack/react-query'
import { Navigate, NavLink, Outlet, useNavigate } from 'react-router'
import { post } from '../lib/api'
import { useMe } from '../lib/auth'
import { useUserEvents } from '../lib/events'

const links = [
  { to: '/tutor', label: 'AI Tutor' },
  { to: '/roadmap', label: 'Roadmap' },
  { to: '/documents', label: 'Tài liệu' },
  { to: '/profile', label: 'Hồ sơ' },
]

export function NavBar({ onLogout }: { onLogout?: () => void }) {
  return (
    <nav className="flex w-52 shrink-0 flex-col border-r border-slate-200 bg-white p-4" aria-label="Điều hướng chính">
      <div className="mb-6 text-lg font-semibold text-indigo-700">Languages Tutor</div>
      <ul className="flex-1 space-y-1">
        {links.map((l) => (
          <li key={l.to}>
            <NavLink
              to={l.to}
              className={({ isActive }) =>
                `block rounded-md px-3 py-2 text-sm ${isActive ? 'bg-indigo-50 font-medium text-indigo-700' : 'text-slate-600 hover:bg-slate-100'}`
              }
            >
              {l.label}
            </NavLink>
          </li>
        ))}
      </ul>
      {onLogout && (
        <button onClick={onLogout} className="rounded-md px-3 py-2 text-left text-sm text-slate-500 hover:bg-slate-100">
          Đăng xuất
        </button>
      )}
    </nav>
  )
}

function Toasts() {
  const toasts = useUserEvents()
  return (
    <div className="fixed right-4 bottom-4 z-50 space-y-2" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className="rounded-md bg-slate-900 px-4 py-2 text-sm text-white shadow-lg">
          {t.text}
        </div>
      ))}
    </div>
  )
}

export function AppLayout() {
  const me = useMe()
  const qc = useQueryClient()
  const navigate = useNavigate()
  if (me.isLoading) return <p className="p-8 text-slate-500">Đang tải…</p>
  if (!me.data) return <Navigate to="/login" replace />
  if (!me.data.onboarding_completed) return <Navigate to="/onboarding" replace />

  async function logout() {
    await post('/auth/logout').catch(() => undefined)
    qc.clear()
    navigate('/login')
  }

  return (
    <div className="flex min-h-screen">
      <NavBar onLogout={logout} />
      <main className="min-w-0 flex-1">
        <Outlet />
      </main>
      <Toasts />
    </div>
  )
}
