/**
 * The hands-free voice conversation loop (voice mode, ADR-040):
 *
 *   listening → (speech) hearing → (silence) transcribing → thinking
 *     → speaking → listening ...
 *
 * While a reply is spoken the microphone stays open; when the user starts
 * talking over it (barge-in) the reply stops at once and what they say is
 * recorded as the next question. All browser APIs come in as `deps`, so the
 * loop itself is plain logic and is unit tested.
 */
import { VoiceActivityDetector, type VadOptions } from './vad'

export type ConversationPhase =
  | 'off'
  | 'starting'
  | 'listening'
  | 'hearing'
  | 'transcribing'
  | 'thinking'
  | 'speaking'
  | 'error'

export interface ClipHandle {
  /** Stop recording; resolves with the audio (null when nothing was recorded). */
  stop(): Promise<Blob | null>
  /** Stop and throw the audio away. */
  cancel(): void
}

export interface ConversationDeps<Stream = unknown> {
  openMic(): Promise<Stream>
  closeMic(stream: Stream): void
  /** Call `onLevel(level, now)` for every audio frame; returns a stop function. */
  monitorLevel(stream: Stream, onLevel: (level: number, now: number) => void): () => void
  startClip(stream: Stream): ClipHandle
  transcribe(audio: Blob): Promise<string>
  /** Send the question; resolves with the reply to speak (null: nothing to say). */
  ask(question: string): Promise<string | null>
  /** Speak the reply; resolves true when finished, false when stopped. */
  speak(reply: string): Promise<boolean>
  stopSpeaking(): void
  onPhase?(phase: ConversationPhase): void
  onTranscript?(text: string): void
  onError?(error: unknown): void
}

export interface ConversationOptions {
  vad?: Partial<VadOptions>
  /** Longest question; recording ends here even if the user keeps talking. */
  maxUtteranceMs: number
  /** Restart the idle recording this often so it never grows large. */
  idleRestartMs: number
  /** Ignore barge-in during the first moments of a reply (its own echo). */
  bargeInGraceMs: number
}

export const DEFAULT_CONVERSATION_OPTIONS: ConversationOptions = {
  maxUtteranceMs: 60_000,
  idleRestartMs: 30_000,
  bargeInGraceMs: 400,
}

export class VoiceConversation<Stream = unknown> {
  private phase: ConversationPhase = 'off'
  private stream: Stream | null = null
  private stopMonitor: (() => void) | null = null
  private clip: ClipHandle | null = null
  private vad: VoiceActivityDetector
  private options: ConversationOptions
  private clipStartedAt = 0
  private speakingSince = 0
  private generation = 0
  private lastNow = 0

  constructor(
    private deps: ConversationDeps<Stream>,
    options: Partial<ConversationOptions> = {},
  ) {
    this.options = { ...DEFAULT_CONVERSATION_OPTIONS, ...options }
    this.vad = new VoiceActivityDetector(this.options.vad)
  }

  get currentPhase(): ConversationPhase {
    return this.phase
  }

  get active(): boolean {
    return this.phase !== 'off' && this.phase !== 'error'
  }

  private setPhase(phase: ConversationPhase) {
    if (this.phase === phase) return
    this.phase = phase
    this.deps.onPhase?.(phase)
  }

  async start(): Promise<void> {
    if (this.active) return
    const generation = ++this.generation
    this.setPhase('starting')
    try {
      const stream = await this.deps.openMic()
      if (generation !== this.generation) {
        this.deps.closeMic(stream)
        return
      }
      this.stream = stream
      this.stopMonitor = this.deps.monitorLevel(stream, (level, now) => this.onLevel(level, now))
      this.listen()
    } catch (error) {
      this.fail(error)
    }
  }

  stop(): void {
    this.generation++
    this.clip?.cancel()
    this.clip = null
    this.deps.stopSpeaking()
    this.stopMonitor?.()
    this.stopMonitor = null
    if (this.stream) this.deps.closeMic(this.stream)
    this.stream = null
    this.vad.reset()
    this.setPhase('off')
  }

  /** Stop speaking the current reply and listen again (the stop button). */
  interrupt(): void {
    if (this.phase !== 'speaking') return
    this.deps.stopSpeaking()
  }

  private fail(error: unknown) {
    this.deps.onError?.(error)
    this.stop()
    this.setPhase('error')
  }

  private listen(now = this.lastNow, resetDetector = true) {
    if (!this.stream) return
    this.clip?.cancel()
    this.clip = this.deps.startClip(this.stream)
    this.clipStartedAt = now
    if (resetDetector) this.vad.reset()
    this.setPhase('listening')
  }

  private onLevel(level: number, now: number) {
    this.lastNow = now
    const event = this.vad.process(level, now)
    switch (this.phase) {
      case 'listening':
        if (event === 'speech-start') {
          this.setPhase('hearing')
          this.clipStartedAt = Math.min(this.clipStartedAt, now)
        } else if (now - this.clipStartedAt >= this.options.idleRestartMs) {
          // Nothing said for a while: start a fresh, small recording.
          this.listen(now)
        }
        return
      case 'hearing':
        if (event === 'speech-end' || now - this.clipStartedAt >= this.options.maxUtteranceMs) {
          void this.finishUtterance()
        }
        return
      case 'speaking':
        if (event === 'speech-start' && now - this.speakingSince >= this.options.bargeInGraceMs) {
          // Barge-in: the user talks over the reply.
          this.deps.stopSpeaking()
          // Keep the detector's state: it is mid-speech now.
          this.listen(now, false)
          this.setPhase('hearing')
        }
        return
      default:
        return
    }
  }

  private async finishUtterance() {
    const generation = this.generation
    const clip = this.clip
    this.clip = null
    this.setPhase('transcribing')
    try {
      const audio = clip ? await clip.stop() : null
      if (generation !== this.generation) return
      const text = audio ? (await this.deps.transcribe(audio)).trim() : ''
      if (generation !== this.generation) return
      if (!text) {
        this.listen()
        return
      }
      this.deps.onTranscript?.(text)
      this.setPhase('thinking')
      const reply = await this.deps.ask(text)
      if (generation !== this.generation) return
      if (reply && reply.trim()) {
        this.speakingSince = this.lastNow
        this.vad.reset()
        this.setPhase('speaking')
        await this.deps.speak(reply)
        if (generation !== this.generation) return
        // A barge-in has already started the next question.
        if (this.phase !== 'speaking') return
      }
      this.listen()
    } catch (error) {
      if (generation === this.generation) this.fail(error)
    }
  }
}
