/**
 * Voice-activity detection in the browser, from microphone loudness.
 *
 * Nothing leaves the browser to decide when someone is talking: the level
 * of each audio frame is compared with a noise floor that follows the room.
 * Speech starts after `minSpeechMs` above the start threshold and ends after
 * `silenceMs` below the stop threshold. Voice mode uses it to know when a
 * question is finished and, while a reply is being spoken, to notice the
 * user talking over it (barge-in).
 */

export type VadEvent = 'speech-start' | 'speech-end'

export interface VadOptions {
  /** Loudness (RMS, 0..1) that always counts as speech. */
  minStartLevel: number
  /** How far above the noise floor speech must be (ratio). */
  startRatio: number
  /** Speech continues while the level stays above floor × this ratio. */
  stopRatio: number
  /** Time above the start threshold before speech starts. */
  minSpeechMs: number
  /** Silence that ends speech. */
  silenceMs: number
  /** How quickly the noise floor follows a quiet room (0..1 per frame). */
  floorAdapt: number
}

export const DEFAULT_VAD_OPTIONS: VadOptions = {
  minStartLevel: 0.02,
  startRatio: 3,
  stopRatio: 1.8,
  minSpeechMs: 180,
  silenceMs: 1100,
  floorAdapt: 0.05,
}

/** Root mean square of a frame of samples in -1..1. */
export function rmsLevel(samples: ArrayLike<number>): number {
  if (!samples.length) return 0
  let sum = 0
  for (let i = 0; i < samples.length; i++) {
    sum += samples[i] * samples[i]
  }
  return Math.sqrt(sum / samples.length)
}

export class VoiceActivityDetector {
  private options: VadOptions
  private floor = 0.005
  private aboveSince: number | null = null
  private belowSince: number | null = null
  private _speaking = false
  private _speechStartedAt: number | null = null

  constructor(options: Partial<VadOptions> = {}) {
    this.options = { ...DEFAULT_VAD_OPTIONS, ...options }
  }

  get speaking(): boolean {
    return this._speaking
  }

  get noiseFloor(): number {
    return this.floor
  }

  /** When the current (or last) stretch of speech started. */
  get speechStartedAt(): number | null {
    return this._speechStartedAt
  }

  get startThreshold(): number {
    return Math.max(this.options.minStartLevel, this.floor * this.options.startRatio)
  }

  get stopThreshold(): number {
    return Math.max(this.options.minStartLevel * 0.6, this.floor * this.options.stopRatio)
  }

  reset(): void {
    this.aboveSince = null
    this.belowSince = null
    this._speaking = false
    this._speechStartedAt = null
  }

  /** Feed one frame's level at time `now` (ms); returns an event or null. */
  process(level: number, now: number): VadEvent | null {
    const { minSpeechMs, silenceMs, floorAdapt } = this.options
    if (!this._speaking) {
      // Only a quiet room moves the floor, so speech cannot raise it.
      if (level < this.startThreshold) {
        this.floor = this.floor + (level - this.floor) * floorAdapt
        this.floor = Math.max(0.001, this.floor)
        this.aboveSince = null
        return null
      }
      if (this.aboveSince === null) this.aboveSince = now
      if (now - this.aboveSince >= minSpeechMs) {
        this._speaking = true
        this._speechStartedAt = this.aboveSince
        this.belowSince = null
        return 'speech-start'
      }
      return null
    }
    if (level >= this.stopThreshold) {
      this.belowSince = null
      return null
    }
    if (this.belowSince === null) this.belowSince = now
    if (now - this.belowSince >= silenceMs) {
      this._speaking = false
      this.aboveSince = null
      this.belowSince = null
      return 'speech-end'
    }
    return null
  }
}

/**
 * Reads the microphone level every `intervalMs` and feeds it to a
 * detector. Browser-only (Web Audio).
 */
export class MicLevelMonitor {
  private context: AudioContext | null = null
  private source: MediaStreamAudioSourceNode | null = null
  private analyser: AnalyserNode | null = null
  private timer: ReturnType<typeof setInterval> | null = null
  private buffer: Float32Array<ArrayBuffer> | null = null

  constructor(
    private stream: MediaStream,
    private onLevel: (level: number, now: number) => void,
    private intervalMs = 50,
  ) {}

  start(): void {
    const AudioCtx: typeof AudioContext | undefined =
      typeof window !== 'undefined'
        ? window.AudioContext ??
          (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
        : undefined
    if (!AudioCtx) return
    this.context = new AudioCtx()
    this.source = this.context.createMediaStreamSource(this.stream)
    this.analyser = this.context.createAnalyser()
    this.analyser.fftSize = 1024
    this.buffer = new Float32Array(this.analyser.fftSize)
    this.source.connect(this.analyser)
    this.timer = setInterval(() => {
      if (!this.analyser || !this.buffer) return
      this.analyser.getFloatTimeDomainData(this.buffer)
      this.onLevel(rmsLevel(this.buffer), performance.now())
    }, this.intervalMs)
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer)
    this.timer = null
    try {
      this.source?.disconnect()
    } catch {
      // already disconnected
    }
    void this.context?.close().catch(() => undefined)
    this.context = null
    this.source = null
    this.analyser = null
  }
}
