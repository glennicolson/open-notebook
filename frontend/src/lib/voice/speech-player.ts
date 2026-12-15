/**
 * Plays spoken text piece by piece: while one piece plays, the next one is
 * already being synthesised, so a long reply starts after its first
 * sentence and plays without gaps. One player for the whole app, so
 * starting a reply stops whatever was speaking before.
 */

export type FetchAudio = (text: string, signal: AbortSignal) => Promise<Blob>

export interface AudioLike {
  src: string
  play(): Promise<void>
  pause(): void
  onended: (() => void) | null
  onerror: ((event?: unknown) => void) | null
}

export type PlayerState = 'idle' | 'loading' | 'playing'

export interface PlayerSnapshot {
  state: PlayerState
  /** Who asked to speak (a message id, "ask", "podcast"...). */
  owner: string | null
}

type Listener = (snapshot: PlayerSnapshot) => void

export class SpeechPlayer {
  private snapshot: PlayerSnapshot = { state: 'idle', owner: null }
  private listeners = new Set<Listener>()
  private controller: AbortController | null = null
  private audio: AudioLike | null = null
  private urls: string[] = []
  private run = 0
  private settlePlaying: ((finished: boolean) => void) | null = null

  constructor(
    private createAudio: () => AudioLike = () => new Audio() as unknown as AudioLike,
    private createUrl: (blob: Blob) => string = (blob) => URL.createObjectURL(blob),
    private revokeUrl: (url: string) => void = (url) => URL.revokeObjectURL(url),
  ) {}

  getSnapshot = (): PlayerSnapshot => this.snapshot

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  private set(state: PlayerState, owner: string | null) {
    if (this.snapshot.state === state && this.snapshot.owner === owner) return
    this.snapshot = { state, owner }
    this.listeners.forEach((listener) => listener(this.snapshot))
  }

  isSpeaking(owner?: string): boolean {
    return this.snapshot.state !== 'idle' && (owner === undefined || this.snapshot.owner === owner)
  }

  /** Stop speaking now (the stop button, or the user talking over it). */
  stop(): void {
    this.run++
    this.controller?.abort()
    this.controller = null
    if (this.audio) {
      this.audio.onended = null
      this.audio.onerror = null
      this.audio.pause()
    }
    this.audio = null
    this.settlePlaying?.(false)
    this.settlePlaying = null
    this.urls.forEach((url) => this.revokeUrl(url))
    this.urls = []
    this.set('idle', null)
  }

  /**
   * Speak `pieces` in order. Resolves true when everything was played,
   * false when stopped (or replaced) before the end. Throws when a piece
   * could not be synthesised or played.
   */
  async speak(owner: string, pieces: string[], fetchAudio: FetchAudio): Promise<boolean> {
    this.stop()
    const run = ++this.run
    const texts = pieces.filter((piece) => piece.trim())
    if (!texts.length) return true
    const controller = new AbortController()
    this.controller = controller
    this.set('loading', owner)

    const fetchPiece = (index: number): Promise<string> =>
      fetchAudio(texts[index], controller.signal).then((blob) => {
        const url = this.createUrl(blob)
        this.urls.push(url)
        return url
      })

    let next: Promise<string> | null = fetchPiece(0)
    try {
      for (let i = 0; i < texts.length; i++) {
        const url: string = await next!
        if (run !== this.run) return false
        // Start synthesising the following piece while this one plays.
        next = i + 1 < texts.length ? fetchPiece(i + 1) : null
        next?.catch(() => undefined)
        const finished = await this.playUrl(url, owner, run)
        if (!finished) return false
      }
      return true
    } catch (error) {
      if (run !== this.run || controller.signal.aborted) return false
      this.stop()
      throw error
    } finally {
      if (run === this.run) {
        this.controller = null
        this.urls.forEach((url) => this.revokeUrl(url))
        this.urls = []
        this.audio = null
        this.set('idle', null)
      }
    }
  }

  private playUrl(url: string, owner: string, run: number): Promise<boolean> {
    return new Promise<boolean>((resolve, reject) => {
      if (run !== this.run) return resolve(false)
      this.settlePlaying = resolve
      const audio = this.createAudio()
      this.audio = audio
      audio.onended = () => resolve(run === this.run)
      audio.onerror = () => reject(new Error('Audio playback failed'))
      audio.src = url
      this.set('playing', owner)
      audio.play().catch((error) => {
        if (run !== this.run) resolve(false)
        else reject(error)
      })
    })
  }
}

/** The app-wide player. */
export const speechPlayer = new SpeechPlayer()
