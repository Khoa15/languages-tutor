import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'
import { AppLayout } from './components/AppLayout'

describe('AppLayout', () => {
  it('renders the four main navigation links', () => {
    const router = createMemoryRouter([{ path: '/', element: <AppLayout /> }])
    render(<RouterProvider router={router} />)
    for (const label of ['AI Tutor', 'Roadmap', 'Tài liệu', 'Hồ sơ']) {
      expect(screen.getByRole('link', { name: label })).toBeInTheDocument()
    }
  })
})
