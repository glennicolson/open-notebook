/**
 * Recording in the browser with MediaRecorder, cut into self-contained parts.
 *
 * A long recording is not one MediaRecorder run with time slices: only the
 * first slice of such a run carries the file header, so a slice on its own
 * cannot be transcribed. Instead the recorder is restarted every
 * `partSeconds` (the next one starts before the previous one stops, so no
 * audio falls between them). Every part is then a complete file with its own
 * start time, uploaded while the recording goes on (ADR-040).
 */

export const MIME_CANDIDATES = [
  'audio/webm;codecs=opus',
  'audio/webm',
  'audio/mp4',
  'audio/ogg;codecs=opus',
  'audio/aac',
] as const

/** The first audio type this browser can record, or undefined (browser default). */
export function pickMimeType(
  isSupported: (type: string) => boolean = (type) =>
    typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported?.(type),
): string | undefined {
  return MIME_CANDIDATES.find((type) => {
    try {
      return isSupported(type)
    } catch {
      return false
    }
  })
}

/** File extension for an audio type, for the upload's file name. */
export function extensionFor(mimeType: string): string {
  const base = mimeType.split(';')[0].trim().toLowerCase()
  if (base.endsWith('/webm')) return 'webm'
  if (base === 'audio/mp4' || base === 'audio/x-m4a') return 'm4a'
  if (base.endsWith('/ogg')) return 'ogg'
  if (base === 'audio/aac') return 'aac'
  if (base === 'audio/mpeg') return 'mp3'
  if (base.endsWith('/wav')) return 'wav'
  return 'webm'
}

export function isRecordingSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof MediaRecorder !== 'undefined' &&
    !!navigator.mediaDevices?.getUserMedia
  )
}

/** Ask for the microphone, with the browser's echo cancellation on so a
 * spoken reply is not heard as the user talking. */
export async function openMicrophone(): Promise<MediaStream> {
  return navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  })
}

export function stopStream(stream: MediaStream | null | undefined): void {
  stream?.getTracks().forEach((track) => track.stop())
}

export interface RecordedPart {
  index: number
  blob: Blob
  mimeType: string
  /** Seconds of recording (pauses excluded) before this part began. */
  startSeconds: number
  durationSeconds: number
}

export type StopReason = 'user' | 'limit' | 'error'

interface RecorderLike {
  state: string
  mimeType: string
  start(): void
  stop(): void
  ondataavailable: ((event: { data: Blob }) => void) | null
  onstop: (() => void) | null
  onerror: ((event: unknown) => void) | null
}

export interface SegmentedRecorderOptions {
  partSeconds: number
  maxSeconds: number
  mimeType?: string
  onPart: (part: RecordedPart) => void
  /** Called once when recording stops by itself (limit reached, error). */
  onAutoStop?: (reason: StopReason) => void
  now?: () => number
  createRecorder?: (stream: MediaStream, mimeType?: string) => RecorderLike
}

const defaultCreateRecorder = (stream: MediaStream, mimeType?: string): RecorderLike =>
  new MediaRecorder(stream, mimeType ? { mimeType } : undefined) as unknown as RecorderLike

export class SegmentedRecorder {
  private options: Required<Omit<SegmentedRecorderOptions, 'mimeType' | 'onAutoStop'>> &
    Pick<SegmentedRecorderOptions, 'mimeType' | 'onAutoStop'>
  private current: RecorderLike | null = null
  private currentStartedAt = 0
  private currentStartSeconds = 0
  private nextIndex = 0
  /** Active seconds in finished segments. */
  private doneSeconds = 0
  private rotateTimer: ReturnType<typeof setTimeout> | null = null
  private limitTimer: ReturnType<typeof setTimeout> | null = null
  private pending = new Set<Promise<void>>()
  /** When each recorder was told to stop (its onstop event comes later). */
  private stoppedAt = new WeakMap<RecorderLike, number>()
  private _state: 'idle' | 'recording' | 'paused' | 'stopped' = 'idle'

  constructor(
    private stream: MediaStream,
    options: SegmentedRecorderOptions,
  ) {
    this.options = {
      now: () => performance.now(),
      createRecorder: defaultCreateRecorder,
      ...options,
    }
  }

  get state() {
    return this._state
  }

  /** Seconds recorded so far, pauses excluded. */
  get elapsedSeconds(): number {
    if (this._state === 'recording' && this.current) {
      return this.doneSeconds + (this.options.now() - this.currentStartedAt) / 1000
    }
    return this.doneSeconds
  }

  start(): void {
    if (this._state !== 'idle') return
    this._state = 'recording'
    this.beginSegment()
  }

  pause(): Promise<void> {
    if (this._state !== 'recording') return Promise.resolve()
    this._state = 'paused'
    this.clearTimers()
    return this.endSegment()
  }

  resume(): void {
    if (this._state !== 'paused') return
    this._state = 'recording'
    this.beginSegment()
  }

  /** Stop and wait until the last part has been handed to `onPart`. */
  async stop(reason: StopReason = 'user'): Promise<void> {
    if (this._state === 'stopped' || this._state === 'idle') {
      this._state = 'stopped'
      return
    }
    const wasRecording = this._state === 'recording'
    this._state = 'stopped'
    this.clearTimers()
    if (wasRecording) await this.endSegment()
    await Promise.all([...this.pending])
    if (reason !== 'user') this.options.onAutoStop?.(reason)
  }

  private clearTimers() {
    if (this.rotateTimer) clearTimeout(this.rotateTimer)
    if (this.limitTimer) clearTimeout(this.limitTimer)
    this.rotateTimer = null
    this.limitTimer = null
  }

  private beginSegment() {
    const recorder = this.options.createRecorder(this.stream, this.options.mimeType)
    const chunks: Blob[] = []
    const index = this.nextIndex++
    const startSeconds = this.doneSeconds
    const startedAt = this.options.now()
    let resolveDone: () => void = () => undefined
    const done = new Promise<void>((resolve) => {
      resolveDone = resolve
    })
    this.pending.add(done)

    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) chunks.push(event.data)
    }
    recorder.onstop = () => {
      const endedAt = this.stoppedAt.get(recorder) ?? this.options.now()
      const durationSeconds = Math.max(0, (endedAt - startedAt) / 1000)
      const mimeType = recorder.mimeType || this.options.mimeType || 'audio/webm'
      if (chunks.length) {
        this.options.onPart({
          index,
          blob: new Blob(chunks, { type: mimeType }),
          mimeType,
          startSeconds,
          durationSeconds,
        })
      }
      this.pending.delete(done)
      resolveDone()
    }
    recorder.onerror = () => {
      void this.stop('error')
    }
    recorder.start()

    this.current = recorder
    this.currentStartedAt = startedAt
    this.currentStartSeconds = startSeconds

    const remaining = this.options.maxSeconds - this.doneSeconds
    const untilRotate = Math.min(this.options.partSeconds, remaining)
    if (remaining <= this.options.partSeconds) {
      this.limitTimer = setTimeout(() => void this.stop('limit'), remaining * 1000)
    } else {
      this.rotateTimer = setTimeout(() => this.rotate(), untilRotate * 1000)
    }
  }

  /** Start the next part, then stop the current one. */
  private rotate() {
    if (this._state !== 'recording' || !this.current) return
    const previous = this.current
    const elapsed = (this.options.now() - this.currentStartedAt) / 1000
    this.doneSeconds = this.currentStartSeconds + elapsed
    this.current = null
    this.beginSegment()
    this.stoppedAt.set(previous, this.options.now())
    if (previous.state !== 'inactive') previous.stop()
  }

  private endSegment(): Promise<void> {
    const recorder = this.current
    if (!recorder) return Promise.resolve()
    const elapsed = (this.options.now() - this.currentStartedAt) / 1000
    this.doneSeconds = this.currentStartSeconds + elapsed
    this.current = null
    const waits = [...this.pending]
    this.stoppedAt.set(recorder, this.options.now())
    if (recorder.state !== 'inactive') recorder.stop()
    return Promise.all(waits).then(() => undefined)
  }
}

/**
 * Record one short clip (a dictated message). Resolves with the audio when
 * `stop()` is called or `maxSeconds` is reached.
 */
export function recordClip(
  stream: MediaStream,
  maxSeconds: number,
  options: Pick<SegmentedRecorderOptions, 'now' | 'createRecorder' | 'onAutoStop'> = {},
): { stop: () => Promise<Blob | null>; done: Promise<Blob | null>; recorder: SegmentedRecorder } {
  const parts: RecordedPart[] = []
  let resolveDone: (blob: Blob | null) => void = () => undefined
  const done = new Promise<Blob | null>((resolve) => {
    resolveDone = resolve
  })
  const finish = () => {
    if (!parts.length) return resolveDone(null)
    resolveDone(new Blob(parts.map((p) => p.blob), { type: parts[0].mimeType }))
  }
  const recorder = new SegmentedRecorder(stream, {
    ...options,
    partSeconds: maxSeconds + 1,
    maxSeconds,
    mimeType: pickMimeType(),
    onPart: (part) => parts.push(part),
    onAutoStop: (reason) => {
      options.onAutoStop?.(reason)
      finish()
    },
  })
  recorder.start()
  return {
    recorder,
    done,
    stop: async () => {
      await recorder.stop('user')
      finish()
      return done
    },
  }
}
