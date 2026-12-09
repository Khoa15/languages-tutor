import { NavLink, Outlet } from 'react-router'

const links = [
  { to: '/tutor', label: 'AI Tutor' },
  { to: '/roadmap', label: 'Roadmap' },
  { to: '/documents', label: 'Tài liệu' },
  { to: '/profile', label: 'Hồ sơ' },
]

export function AppLayout() {
  return (
    <div className="flex min-h-screen">
      <nav className="w-52 shrink-0 border-r border-slate-200 bg-white p-4" aria-label="Điều hướng chính">
        <div className="mb-6 text-lg font-semibold text-indigo-700">Languages Tutor</div>
        <ul className="space-y-1">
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
      </nav>
      <main className="min-w-0 flex-1">
        <Outlet />
      </main>
    </div>
  )
}
