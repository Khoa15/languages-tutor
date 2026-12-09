import { createBrowserRouter, Navigate } from 'react-router'
import { AppLayout } from './components/AppLayout'
import { DocumentsPage } from './pages/DocumentsPage'
import { LoginPage } from './pages/LoginPage'
import { ProfilePage } from './pages/ProfilePage'
import { RoadmapPage } from './pages/RoadmapPage'
import { TutorPage } from './pages/TutorPage'

export const router = createBrowserRouter([
  { path: '/login', element: <LoginPage /> },
  {
    element: <AppLayout />,
    children: [
      { index: true, element: <Navigate to="/tutor" replace /> },
      { path: '/tutor/:sessionId?', element: <TutorPage /> },
      { path: '/roadmap', element: <RoadmapPage /> },
      { path: '/documents', element: <DocumentsPage /> },
      { path: '/profile', element: <ProfilePage /> },
    ],
  },
])
