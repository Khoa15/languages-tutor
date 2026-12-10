import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useNavigate, useParams } from 'react-router'
import { CardView } from '../components/Cards'
import { Markdown } from '../components/Markdown'
import { Orb } from '../components/Orb'
import { TodayStep } from '../components/TodayStep'
import { Button, ErrorText } from '../components/ui'
import { API_BASE, api, del, post } from '../lib/api'
import { postStream } from '../lib/sse'
import type { Card, ChatMessage, ChatSession, OrbState } from '../lib/types'
import { VoiceClient } from '../lib/voice'

type SessionDetail = ChatSession & { messages: ChatMessage[] }

export function TutorPage() {
  const { sessionId } = useParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const sessions = useQuery({ queryKey: ['sessions'], queryFn: () => api<ChatSession[]>('/chat/sessions') })
  const detail = useQuery({
    queryKey: ['session', sessionId],
    queryFn: () => api<SessionDetail>(`/chat/sessions/${sessionId}`),
    enabled: !!sessionId,
  })
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [orb, setOrb] = useState<OrbState>('idle')
  const [toolLabel, setToolLabel] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const abortRef = useRef<AbortController | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const voiceRef = useRef<VoiceClient | null>(null)
  const [voiceOn, setVoiceOn] = useState(false)
  const [level, setLevel] = useState(0)
  const [latency, setLatency] = useState<Record<string, number> | null>(null)

  useEffect(() => () => void voiceRef.current?.stop(), [])

  async function toggleVoice() {
    if (voiceRef.current) {
      await voiceRef.current.stop()
      voiceRef.current = null
      setVoiceOn(false)
      return
    }
    setError(null)
    let sid = sessionId
    const patchDraft = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((ms) => ms.map((m) => (m.id === 'pending' ? fn(m) : m)))
    const client = new VoiceClient(
      {
        onState: setOrb,
        onLevel: setLevel,
        onReady: (id) => {
          if (id !== sid) {
            sid = id
            qc.invalidateQueries({ queryKey: ['sessions'] })
            navigate(`/tutor/${id}`)
          }
        },
        onTranscript: (text) => {
          const now = new Date().toISOString()
          const base: ChatMessage = {
            id: 'pending', role: 'assistant', content: '', modality: 'voice', interrupted: false, cards: [],
            tools: [], rating: null, created_at: now, pending: true,
          }
          setMessages((ms) => [
            ...ms.filter((m) => m.id !== 'pending'),
            { ...base, id: 'user-' + now, role: 'user', content: text, pending: false },
            base,
          ])
        },
        onToken: (text) => patchDraft((m) => ({ ...m, content: m.content + text })),
        onTurnEnd: ({ latency: lat, interrupted }) => {
          if (lat) setLatency(lat)
          if (interrupted) patchDraft((m) => ({ ...m, id: 'stopped-' + Date.now(), interrupted: true, pending: false }))
          qc.invalidateQueries({ queryKey: ['session', sid] })
        },
        onError: (msg) => setError(new Error(msg)),
      },
      sessionId,
    )
    voiceRef.current = client
    setVoiceOn(true)
    try {
      await client.start()
    } catch (err) {
      setError(err instanceof Error && err.name === 'NotAllowedError' ? new Error('Bạn cần cho phép dùng micro.') : err)
      await client.stop()
      voiceRef.current = null
      setVoiceOn(false)
    }
  }

  useEffect(() => {
    // Never let a background refetch clobber a reply that is still streaming.
    if (detail.data && !abortRef.current) setMessages(detail.data.messages)
  }, [detail.data])
  useEffect(() => {
    if (!sessionId) setMessages([])
  }, [sessionId])
  useEffect(() => {
    bottomRef.current?.scrollIntoView?.({ behavior: 'smooth' })
  }, [messages])

  async function newSession() {
    const s = await post<ChatSession>('/chat/sessions', {})
    await qc.invalidateQueries({ queryKey: ['sessions'] })
    navigate(`/tutor/${s.id}`)
    return s.id
  }

  async function send(e?: FormEvent) {
    e?.preventDefault()
    const content = input.trim()
    if (!content || abortRef.current) return
    setError(null)
    setInput('')
    const sid = sessionId ?? (await newSession())
    const now = new Date().toISOString()
    const draft: ChatMessage = {
      id: 'pending', role: 'assistant', content: '', modality: 'text', interrupted: false, cards: [], tools: [],
      rating: null, created_at: now, pending: true,
    }
    setMessages((m) => [...m, { ...draft, id: 'user-' + now, role: 'user', content, pending: false }, draft])
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setOrb('thinking')
    const patchDraft = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((ms) => ms.map((m) => (m.id === 'pending' ? fn(m) : m)))
    try {
      for await (const ev of postStream(`/chat/sessions/${sid}/messages`, { content }, ctrl.signal)) {
        if (ev.event === 'token') {
          setOrb('speaking')
          setToolLabel(null)
          patchDraft((m) => ({ ...m, content: m.content + (ev.data as { text: string }).text }))
        } else if (ev.event === 'tool_start') {
          setOrb('thinking')
          setToolLabel((ev.data as { label: string }).label)
        } else if (ev.event === 'tool_end') {
          setToolLabel(null)
        } else if (ev.event === 'card') {
          patchDraft((m) => ({ ...m, cards: [...m.cards, ev.data as Card] }))
        } else if (ev.event === 'error') {
          setError((ev.data as { message: string }).message)
          setOrb('error')
        } else if (ev.event === 'done') {
          const id = (ev.data as { message_id: string | null }).message_id
          patchDraft((m) => ({ ...m, id: id ?? 'local-' + now, pending: false }))
        } else if (ev.event === 'roadmap_updated') {
          qc.invalidateQueries({ queryKey: ['roadmap'] })
        }
      }
      setOrb((o) => (o === 'error' ? o : 'idle'))
    } catch (err) {
      if ((err as Error).name === 'AbortError') {
        patchDraft((m) => ({ ...m, id: 'stopped-' + now, interrupted: true, pending: false }))
        setOrb('interrupted')
      } else {
        setError(err)
        setOrb('error')
      }
    } finally {
      abortRef.current = null
      setToolLabel(null)
      qc.invalidateQueries({ queryKey: ['sessions'] })
      qc.invalidateQueries({ queryKey: ['session', sid] })
    }
  }

  async function rate(id: string, rating: 1 | -1) {
    await post(`/chat/messages/${id}/rating`, { rating })
    setMessages((ms) => ms.map((m) => (m.id === id ? { ...m, rating } : m)))
  }

  async function removeSession(id: string) {
    if (!window.confirm('Xóa buổi học này?')) return
    await del(`/chat/sessions/${id}`)
    await qc.invalidateQueries({ queryKey: ['sessions'] })
    if (id === sessionId) navigate('/tutor')
  }

  const busy = abortRef.current !== null || (!voiceOn && messages.some((m) => m.pending))

  return (
    <div className="flex h-screen">
      <aside className="hidden w-56 shrink-0 flex-col border-r border-slate-200 bg-white md:flex">
        <div className="p-3">
          <Button className="w-full" onClick={newSession}>
            + Buổi học mới
          </Button>
        </div>
        <ul className="flex-1 overflow-y-auto px-2 text-sm">
          {sessions.data?.map((s) => (
            <li key={s.id} className="group flex items-center">
              <button
                className={`flex-1 truncate rounded-md px-2 py-2 text-left ${s.id === sessionId ? 'bg-indigo-50 text-indigo-700' : 'hover:bg-slate-100'}`}
                onClick={() => navigate(`/tutor/${s.id}`)}
              >
                {s.title}
              </button>
              <button
                aria-label="Xóa buổi học"
                className="hidden px-1 text-slate-400 hover:text-rose-600 group-hover:block"
                onClick={() => removeSession(s.id)}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex flex-col items-center gap-1 border-b border-slate-200 bg-white py-3">
          <Orb state={orb} level={level} size={72} />
          {voiceOn && (
            <span className="text-xs text-slate-500">
              Cứ nói tự nhiên, bạn có thể ngắt lời Tutor bất cứ lúc nào.
              {latency?.first_audio_ms ? ` Độ trễ: ${(latency.first_audio_ms / 1000).toFixed(1)} s` : ''}
            </span>
          )}
        </div>
        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          {messages.length === 0 && (
            <p className="text-center text-slate-500">
              Chào bạn! Hãy hỏi Tutor bất cứ điều gì, hoặc thử: “Quiz me”, “Let’s practise a job interview”.
            </p>
          )}
          {messages.map((m) => (
            <MessageView key={m.id} m={m} onRate={rate} />
          ))}
          {toolLabel && <p className="text-sm italic text-slate-500">{toolLabel}</p>}
          <ErrorText error={error} />
          <div ref={bottomRef} />
        </div>
        <form onSubmit={send} className="flex gap-2 border-t border-slate-200 bg-white p-4">
          <textarea
            className="h-12 flex-1 resize-none rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            placeholder="Nhắn cho Tutor… (Enter để gửi, Shift+Enter xuống dòng)"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) send(e)
            }}
          />
          <button
            type="button"
            onClick={toggleVoice}
            disabled={busy && !voiceOn}
            aria-label={voiceOn ? 'Kết thúc nói chuyện' : 'Nói chuyện với Tutor'}
            title={voiceOn ? 'Kết thúc nói chuyện' : 'Nói chuyện với Tutor'}
            aria-pressed={voiceOn}
            className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-md border transition-colors disabled:opacity-50 ${
              voiceOn
                ? 'animate-pulse border-rose-600 bg-rose-600 text-white hover:bg-rose-700'
                : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <rect x="9" y="3" width="6" height="11" rx="3" />
              <path d="M5 11a7 7 0 0 0 14 0M12 18v3" strokeLinecap="round" />
            </svg>
          </button>
          {busy ? (
            <Button type="button" variant="secondary" onClick={() => abortRef.current?.abort()}>
              Dừng
            </Button>
          ) : (
            <Button type="submit" disabled={!input.trim()}>
              Gửi
            </Button>
          )}
        </form>
      </section>
      <TodayStep />
    </div>
  )
}

function MessageView({ m, onRate }: { m: ChatMessage; onRate: (id: string, r: 1 | -1) => void }) {
  if (m.role === 'event')
    return <p className="text-center text-xs text-slate-500">{m.content}</p>
  const mine = m.role === 'user'
  const persisted = !m.pending && !m.id.startsWith('user-') && !m.id.startsWith('stopped-') && !m.id.startsWith('local-')
  return (
    <div className={`flex ${mine ? 'justify-end' : 'justify-start'}`}>
      <div className={`${m.cards.some((c) => c.kind === 'ielts_task1') ? 'w-full max-w-2xl' : 'max-w-[80%]'} space-y-2 ${mine ? 'items-end' : ''}`}>
        {(m.content || m.pending) && (
          <div
            className={`rounded-2xl px-4 py-2 text-sm ${mine ? 'bg-indigo-600 text-white' : 'border border-slate-200 bg-white'}`}
          >
            {mine ? m.content : <Markdown>{m.content || '…'}</Markdown>}
            {m.interrupted && <span className="ml-1 text-xs text-slate-400">(đã dừng)</span>}
          </div>
        )}
        {m.cards.map((c) => (
          <CardView key={c.id} card={c} />
        ))}
        {!mine && persisted && (
          <div className="flex gap-1 text-xs text-slate-400">
            <button
              aria-label="Nghe"
              onClick={() => void new Audio(`${API_BASE}/chat/messages/${m.id}/audio`).play().catch(() => undefined)}
            >
              🔊
            </button>
            <button aria-label="Thích" className={m.rating === 1 ? 'text-emerald-600' : ''} onClick={() => onRate(m.id, 1)}>
              👍
            </button>
            <button
              aria-label="Không thích"
              className={m.rating === -1 ? 'text-rose-600' : ''}
              onClick={() => onRate(m.id, -1)}
            >
              👎
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
