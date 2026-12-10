import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ChartSpec, IeltsTask1Card as Task1 } from '../lib/types'
import { IeltsChart, niceTicks } from './IeltsChart'
import { countWords, IeltsTask1Card } from './IeltsTask1Card'

afterEach(cleanup)

const base: Omit<ChartSpec, 'chart_type'> = {
  version: 1,
  title: 'Test chart',
  description: 'the something of something',
  unit: '%',
  x_label: 'Year',
  y_label: '% of households',
  categories: ['2000', '2010', '2020'],
  series: [
    { name: 'Canada', values: [40, 70, 90], mark: null },
    { name: 'Kenya', values: [5, 25, 55], mark: null },
  ],
  stacked: false,
  table: null,
  stages: [],
  cyclic: false,
  maps: [],
  note: 'Fictional data for practice',
}

const specs: ChartSpec[] = [
  { ...base, chart_type: 'line' },
  { ...base, chart_type: 'bar' },
  { ...base, chart_type: 'bar', stacked: true, unit: 'TWh' },
  {
    ...base,
    chart_type: 'mixed',
    series: [
      { name: 'Train', values: [10, 20, 30], mark: 'bar' },
      { name: 'Total', values: [15, 30, 45], mark: 'line' },
    ],
  },
  {
    ...base,
    chart_type: 'pie',
    categories: ['Gas', 'Oil', 'Solar'],
    series: [
      { name: '1990', values: [50, 40, 10], mark: null },
      { name: '2020', values: [30, 20, 50], mark: null },
    ],
  },
  { ...base, chart_type: 'table', table: { columns: ['2010', '2020'], rows: [{ label: 'USA', values: [600, 874] }, { label: 'UK', values: [300, 410] }] } },
  { ...base, chart_type: 'process', stages: [{ label: 'Collection', detail: '' }, { label: 'Cleaning', detail: '' }, { label: 'Melting', detail: '' }, { label: 'Moulding', detail: '' }], cyclic: true },
  {
    ...base,
    chart_type: 'map',
    maps: [
      { label: '1995', features: [{ name: 'Farmland', kind: 'green', x: 0, y: 0, w: 40, h: 40 }, { name: 'Road', kind: 'road', x: 0, y: 50, w: 100, h: 8 }] },
      { label: 'Today', features: [{ name: 'Housing estate', kind: 'housing', x: 0, y: 0, w: 40, h: 40 }, { name: 'Road', kind: 'road', x: 0, y: 50, w: 100, h: 8 }] },
    ],
  },
]

describe('IeltsChart', () => {
  it.each(specs.map((s) => [`${s.chart_type}${s.stacked ? ' stacked' : ''}`, s] as const))('renders a %s', (_, spec) => {
    render(<IeltsChart spec={spec} />)
    expect(screen.getByTestId(`chart-${spec.chart_type}`)).toBeInTheDocument()
    expect(screen.getByText('Test chart')).toBeInTheDocument()
    expect(screen.getByText('Số liệu giả lập để luyện tập')).toBeInTheDocument()
  })

  it('shows a legend, a hover tooltip and a table view for data charts', () => {
    const { container } = render(<IeltsChart spec={specs[0]} />)
    expect(screen.getByText('Canada')).toBeInTheDocument()
    expect(container.querySelectorAll('polyline')).toHaveLength(2)
    const hit = container.querySelectorAll('rect[fill="transparent"]')[1]
    fireEvent.mouseMove(hit, { clientX: 10, clientY: 10 })
    expect(screen.getByRole('tooltip')).toHaveTextContent('Kenya: 25%')
    fireEvent.click(screen.getByText('Xem dạng bảng'))
    expect(screen.getByRole('table')).toHaveTextContent('90%')
  })

  it('draws one bar per value and labels pie slices', () => {
    const { container } = render(<IeltsChart spec={specs[1]} />)
    expect(container.querySelectorAll('path')).toHaveLength(6)
    render(<IeltsChart spec={specs[4]} />)
    expect(screen.getAllByText('50%').length).toBe(2)
  })

  it('computes round ticks', () => {
    expect(niceTicks(0, 93)).toEqual([0, 20, 40, 60, 80, 100])
    expect(niceTicks(-4, 26)).toEqual([-10, 0, 10, 20, 30])
  })
})

describe('IeltsTask1Card', () => {
  afterEach(() => vi.restoreAllMocks())

  const card: Task1 = {
    kind: 'ielts_task1',
    id: 't1',
    chart_type: 'line',
    level: 'C1',
    topic: 'internet',
    prompt: 'The graph below shows the percentage of households with internet access.\n\nWrite at least 150 words.',
    spec: specs[0],
    min_words: 150,
    time_minutes: 20,
    attempts: 0,
    submission: null,
  }

  it('counts words like the backend', () => {
    expect(countWords("Overall, Canada's figure rose to 93.5% in 2020.")).toBe(8)
  })

  it('submits the essay and shows the 4 criteria', async () => {
    const graded: Task1 = {
      ...card,
      attempts: 1,
      submission: {
        id: 's1', essay: 'x', created_at: '', overall: 6.5, word_count: 160, method: 'llm', overview_present: true,
        scores: { task_achievement: 6, coherence_cohesion: 7, lexical_resource: 6, grammatical_range_accuracy: 7 },
        feedback: { task_achievement: 'TA ok', coherence_cohesion: 'CC ok', lexical_resource: 'LR ok', grammatical_range_accuracy: 'GRA ok' },
        covered_features: [], missed_features: ['Kenya peaked at 60%'], figures: { matched: [], unmatched: ['71'] },
        model_overview: 'Overall, both rose.',
      },
    }
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) =>
      new Response(JSON.stringify(init?.method === 'POST' ? graded : card), { status: 200 }),
    )
    vi.stubGlobal('fetch', fetchMock)
    render(
      <QueryClientProvider client={new QueryClient()}>
        <IeltsTask1Card card={card} />
      </QueryClientProvider>,
    )
    expect(screen.getByText(/The graph below shows/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Bài viết Task 1'), { target: { value: 'word '.repeat(30) } })
    expect(screen.getByText('30 / 150 từ')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Nộp bài để chấm'))
    await waitFor(() => expect(screen.getByTestId('task1-result')).toBeInTheDocument())
    expect(screen.getByText('6.5')).toBeInTheDocument()
    for (const label of ['Task Achievement', 'Coherence & Cohesion', 'Lexical Resource', 'Grammatical Range & Accuracy'])
      expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.getByText('Kenya peaked at 60%')).toBeInTheDocument()
    expect(screen.getByText('71')).toBeInTheDocument()
    const post = fetchMock.mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(post[0]).toBe('/api/v1/ielts/task1/t1/submissions')
  })
})
