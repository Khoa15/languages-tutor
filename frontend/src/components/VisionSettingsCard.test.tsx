import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { VisionSettings } from '../lib/types'
import { VisionSettingsCard } from './VisionSettingsCard'

const SETTINGS: VisionSettings = {
  enabled: true,
  provider: 'local',
  model: null,
  effective_model: 'qwen2.5vl:7b',
  local_endpoint: 'http://ollama:11434/v1',
  has_api_key: false,
  api_key_hint: null,
  cloud_consent: false,
  cloud_consent_at: null,
  options: {
    local_endpoints: ['http://ollama:11434/v1'],
    providers: [
      { id: 'local', label: 'Local (máy chủ của bạn)', cloud: false, default_model: 'qwen2.5vl:7b', server_key: false },
      { id: 'openai', label: 'OpenAI', cloud: true, default_model: 'gpt-4.1-mini', server_key: false },
    ],
  },
}

afterEach(() => vi.unstubAllGlobals())

describe('VisionSettingsCard', () => {
  it('defaults to local and asks for consent only when a cloud provider is chosen', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        const body = url.includes('local-models') ? { available: true, models: ['qwen2.5vl:7b'] } : SETTINGS
        return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }),
    )
    render(
      <QueryClientProvider client={new QueryClient()}>
        <VisionSettingsCard />
      </QueryClientProvider>,
    )
    const select = (await screen.findByLabelText('Nơi chạy model')) as HTMLSelectElement
    expect(select.value).toBe('local')
    expect(screen.queryByText(/Tôi đồng ý gửi ảnh/)).not.toBeInTheDocument()
    fireEvent.change(select, { target: { value: 'openai' } })
    expect(screen.getByText(/Tôi đồng ý gửi ảnh/)).toBeInTheDocument()
    expect(screen.getByLabelText(/API key OpenAI/)).toHaveAttribute('type', 'password')
  })
})
