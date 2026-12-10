// Realtime voice client: Silero VAD in the browser cuts utterances, which go to tutor-api over
// one WebSocket as WAV frames. Replies come back as text events plus per-sentence audio frames,
// played in order. Speaking while the tutor talks (barge-in) stops playback at once and tells the
// server to cancel the turn.
import { refreshSession } from './api'
import type { OrbState } from './types'
import { encodeWav, rmsLevel } from './wav'

export interface VoiceEvents {
  onState: (s: OrbState) => void
  onLevel: (level: number) => void
  onTranscript: (text: string, turn: number) => void
  onToken: (text: string, turn: number) => void
  onTurnEnd: (info: { turn: number; messageId: string | null; latency?: Record<string, number>; interrupted?: boolean }) => void
  onError: (message: string) => void
  onReady: (sessionId: string) => void
}

type ServerMsg = { type: string; turn?: number; [k: string]: unknown }

interface MicVADLike {
  start: () => void | Promise<void>
  pause: () => void | Promise<void>
  destroy: () => void | Promise<void>
}

class Player {
  private ctx: AudioContext | null = null
  private analyser: AnalyserNode | null = null
  private sources: AudioBufferSourceNode[] = []
  private chain: Promise<void> = Promise.resolve()
  private nextStart = 0
  playing = false
  onIdle: () => void = () => {}

  private ensure() {
    if (!this.ctx) {
      this.ctx = new AudioContext()
      this.analyser = this.ctx.createAnalyser()
      this.analyser.fftSize = 512
      this.analyser.connect(this.ctx.destination)
    }
    return this.ctx
  }

  level(): number {
    if (!this.analyser || !this.playing) return 0
    const data = new Float32Array(this.analyser.fftSize)
    this.analyser.getFloatTimeDomainData(data)
    return rmsLevel(data)
  }

  enqueue(bytes: ArrayBuffer) {
    const ctx = this.ensure()
    // decode in arrival order, schedule back to back
    this.chain = this.chain.then(async () => {
      const audio = await ctx.decodeAudioData(bytes.slice(0))
      const src = ctx.createBufferSource()
      src.buffer = audio
      src.connect(this.analyser!)
      const at = Math.max(ctx.currentTime + 0.02, this.nextStart)
      src.start(at)
      this.nextStart = at + audio.duration
      this.playing = true
      this.sources.push(src)
      src.onended = () => {
        this.sources = this.sources.filter((s) => s !== src)
        if (this.sources.length === 0) {
          this.playing = false
          this.onIdle()
        }
      }
    }).catch(() => undefined)
  }

  stop() {
    for (const s of this.sources) {
      s.onended = null
      try {
        s.stop()
      } catch {
        /* already stopped */
      }
    }
    this.sources = []
    this.chain = Promise.resolve()
    this.nextStart = 0
    this.playing = false
  }

  async close() {
    this.stop()
    await this.ctx?.close()
    this.ctx = null
  }
}

export class VoiceClient {
  private ws: WebSocket | null = null
  private vad: MicVADLike | null = null
  private player = new Player()
  private turn = 0
  private dropUpTo = 0 // audio of interrupted turns is ignored
  private pendingAudioTurn: number | null = null
  private raf = 0
  private micLevel = 0
  private retried = false
  private closed = false
  private turnOpen = false
  private ev: VoiceEvents
  private sessionId?: string

  constructor(ev: VoiceEvents, sessionId?: string) {
    this.ev = ev
    this.sessionId = sessionId
  }

  async start() {
    this.closed = false
    this.ev.onState('thinking')
    await this.connect()
    const { MicVAD } = await import('@ricky0123/vad-web')
    this.vad = await MicVAD.new({
      model: 'v5',
      baseAssetPath: '/vad/',
      onnxWASMBasePath: '/vad/',
      redemptionMs: 600,
      onSpeechStart: () => this.bargeIn(),
      onSpeechEnd: (audio: Float32Array) => this.sendUtterance(audio),
      onFrameProcessed: (_p: unknown, frame: Float32Array) => {
        this.micLevel = rmsLevel(frame)
      },
    })
    await this.vad.start()
    this.player.onIdle = () => {
      if (!this.turnOpen) this.ev.onState('listening')
    }
    this.ev.onState('listening')
    const tick = () => {
      this.ev.onLevel(this.player.playing ? this.player.level() : this.micLevel)
      this.raf = requestAnimationFrame(tick)
    }
    this.raf = requestAnimationFrame(tick)
  }

  private connect(): Promise<void> {
    return new Promise((resolve, reject) => {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      const qs = this.sessionId ? `?session_id=${encodeURIComponent(this.sessionId)}` : ''
      const ws = new WebSocket(`${proto}://${location.host}/api/v1/voice/ws${qs}`)
      ws.binaryType = 'arraybuffer'
      this.ws = ws
      let ready = false
      ws.onmessage = (e) => {
        if (typeof e.data !== 'string') return this.onAudio(e.data as ArrayBuffer)
        const msg = JSON.parse(e.data) as ServerMsg
        if (msg.type === 'ready') {
          ready = true
          this.sessionId = String(msg.session_id)
          this.ev.onReady(this.sessionId)
          resolve()
        } else this.onMessage(msg)
      }
      ws.onclose = async (e) => {
        if (!ready && e.code === 4401 && !this.retried) {
          this.retried = true // access token expired: refresh once, then reconnect
          if (await refreshSession()) return this.connect().then(resolve, reject)
        }
        if (!ready) return reject(new Error(e.code === 4404 ? 'Không tìm thấy buổi học' : 'Không kết nối được voice'))
        if (!this.closed) {
          this.ev.onError('Mất kết nối voice')
          this.ev.onState('error')
        }
      }
    })
  }

  private onMessage(msg: ServerMsg) {
    const turn = msg.turn ?? this.turn
    if (turn < this.turn || turn <= this.dropUpTo) {
      if (msg.type === 'audio') this.pendingAudioTurn = turn
      return
    }
    switch (msg.type) {
      case 'transcript':
        this.turn = turn
        this.turnOpen = !msg.empty
        if (!msg.empty) {
          this.ev.onTranscript(String(msg.text), turn)
          this.ev.onState('thinking')
        } else this.ev.onState('listening')
        break
      case 'token':
        this.ev.onToken(String(msg.text), turn)
        break
      case 'audio':
        this.pendingAudioTurn = turn
        break
      case 'turn_done':
        this.turnOpen = false
        this.ev.onTurnEnd({ turn, messageId: (msg.message_id as string) ?? null, latency: msg.latency as Record<string, number> })
        if (!this.player.playing) this.ev.onState('listening')
        break
      case 'interrupted':
        this.turnOpen = false
        this.dropUpTo = turn
        this.ev.onTurnEnd({ turn, messageId: null, interrupted: true })
        break
      case 'error':
        this.turnOpen = false
        this.ev.onError(String(msg.message ?? 'Lỗi voice'))
        this.ev.onState('listening')
        break
    }
  }

  private onAudio(data: ArrayBuffer) {
    const turn = this.pendingAudioTurn
    this.pendingAudioTurn = null
    if (turn === null || turn <= this.dropUpTo || turn < this.turn) return
    this.player.enqueue(data)
    this.ev.onState('speaking')
  }

  private bargeIn() {
    if (this.player.playing || this.turnOpen) {
      this.player.stop()
      this.dropUpTo = this.turn
      this.send(JSON.stringify({ type: 'barge_in' }))
      this.ev.onState('interrupted')
    } else this.ev.onState('listening')
  }

  private sendUtterance(audio: Float32Array) {
    this.send(encodeWav(audio, 16000))
    this.ev.onState('thinking')
  }

  private send(data: string | ArrayBuffer) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(data)
  }

  async stop() {
    this.closed = true
    cancelAnimationFrame(this.raf)
    await this.vad?.destroy()
    this.vad = null
    this.ws?.close()
    this.ws = null
    await this.player.close()
    this.ev.onLevel(0)
    this.ev.onState('idle')
  }
}
