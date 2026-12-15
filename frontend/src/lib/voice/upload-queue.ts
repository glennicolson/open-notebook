/**
 * Uploads recording parts one at a time, in order, while recording goes on.
 * A failed upload is retried a few times with a growing pause (phones drop
 * off Wi-Fi); a part that still fails is reported and the rest carry on, so
 * the recording keeps what did arrive.
 */
export interface UploadQueueOptions<T> {
  upload: (item: T) => Promise<void>
  attempts?: number
  /** Pause before retry n (1-based), in ms. */
  backoffMs?: (attempt: number) => number
  onChange?: (state: UploadQueueState) => void
  onFailed?: (item: T, error: unknown) => void
  sleep?: (ms: number) => Promise<void>
}

export interface UploadQueueState {
  pending: number
  uploaded: number
  failed: number
  active: boolean
}

export class UploadQueue<T> {
  private items: T[] = []
  private running: Promise<void> | null = null
  private state: UploadQueueState = { pending: 0, uploaded: 0, failed: 0, active: false }
  private options: Required<Omit<UploadQueueOptions<T>, 'onChange' | 'onFailed'>> &
    Pick<UploadQueueOptions<T>, 'onChange' | 'onFailed'>

  constructor(options: UploadQueueOptions<T>) {
    this.options = {
      attempts: 4,
      backoffMs: (attempt) => Math.min(15_000, 1000 * 2 ** (attempt - 1)),
      sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
      ...options,
    }
  }

  get snapshot(): UploadQueueState {
    return { ...this.state }
  }

  private update(patch: Partial<UploadQueueState>) {
    this.state = { ...this.state, ...patch }
    this.options.onChange?.(this.snapshot)
  }

  add(item: T): void {
    this.items.push(item)
    this.update({ pending: this.state.pending + 1 })
    if (!this.running) this.running = this.run()
  }

  /** Resolves when everything added so far has been tried. */
  async drain(): Promise<UploadQueueState> {
    while (this.running) await this.running
    return this.snapshot
  }

  private async run(): Promise<void> {
    this.update({ active: true })
    while (this.items.length) {
      const item = this.items.shift() as T
      let done = false
      let lastError: unknown
      for (let attempt = 1; attempt <= this.options.attempts && !done; attempt++) {
        try {
          await this.options.upload(item)
          done = true
        } catch (error) {
          lastError = error
          if (attempt < this.options.attempts) await this.options.sleep(this.options.backoffMs(attempt))
        }
      }
      if (done) {
        this.update({ pending: this.state.pending - 1, uploaded: this.state.uploaded + 1 })
      } else {
        this.update({ pending: this.state.pending - 1, failed: this.state.failed + 1 })
        this.options.onFailed?.(item, lastError)
      }
    }
    this.update({ active: false })
    this.running = null
  }
}
