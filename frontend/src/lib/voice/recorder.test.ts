import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  extensionFor,
  pickMimeType,
  recordClip,
  type RecordedPart,
  SegmentedRecorder,
} from './recorder'

class FakeRecorder {
  static instances: FakeRecorder[] = []
  state = 'inactive'
  ondataavailable: ((event: { data: Blob }) => void) | null = null
  onstop: (() => void) | null = null
  onerror: ((event: unknown) => void) | null = null
  constructor(public mimeType: string) {
    FakeRecorder.instances.push(this)
  }
  start() {
    this.state = 'recording'
  }
  stop() {
    this.state = 'inactive'
    // Real recorders deliver the data and the stop event asynchronously.
    queueMicrotask(() => {
      this.ondataavailable?.({ data: new Blob([`audio-${FakeRecorder.instances.indexOf(this)}`]) })
      this.onstop?.()
    })
  }
}

const stream = {} as MediaStream
let clock = 0
const now = () => clock

function advance(seconds: number) {
  clock += seconds * 1000
  vi.advanceTimersByTime(seconds * 1000)
}

beforeEach(() => {
  vi.useFakeTimers()
  clock = 0
  FakeRecorder.instances = []
})

afterEach(() => {
  vi.useRealTimers()
})

function make(options: Partial<ConstructorParameters<typeof SegmentedRecorder>[1]> = {}) {
  const parts: RecordedPart[] = []
  const recorder = new SegmentedRecorder(stream, {
    partSeconds: 10,
    maxSeconds: 60,
    mimeType: 'audio/webm',
    onPart: (part) => parts.push(part),
    now,
    createRecorder: (_stream, mimeType) => new FakeRecorder(mimeType ?? 'audio/webm'),
    ...options,
  })
  return { recorder, parts }
}

describe('pickMimeType', () => {
  it('prefers webm/opus and falls back in order', () => {
    expect(pickMimeType(() => true)).toBe('audio/webm;codecs=opus')
    expect(pickMimeType((type) => type === 'audio/mp4')).toBe('audio/mp4')
    expect(pickMimeType(() => false)).toBeUndefined()
    expect(
      pickMimeType(() => {
        throw new Error('no')
      }),
    ).toBeUndefined()
  })

  it('maps types to file extensions', () => {
    expect(extensionFor('audio/webm;codecs=opus')).toBe('webm')
    expect(extensionFor('audio/mp4')).toBe('m4a')
    expect(extensionFor('audio/ogg;codecs=opus')).toBe('ogg')
  })
})

describe('SegmentedRecorder', () => {
  it('cuts the recording into self-contained parts with start times', async () => {
    const { recorder, parts } = make()
    recorder.start()
    advance(10)
    await Promise.resolve()
    // A new recorder was started before the first one stopped.
    expect(FakeRecorder.instances).toHaveLength(2)
    advance(10)
    advance(4)
    expect(recorder.elapsedSeconds).toBeCloseTo(24)
    await recorder.stop()
    expect(parts.map((p) => [p.index, p.startSeconds, p.durationSeconds])).toEqual([
      [0, 0, 10],
      [1, 10, 10],
      [2, 20, 4],
    ])
    expect(parts.every((p) => p.blob.size > 0)).toBe(true)
    expect(recorder.state).toBe('stopped')
  })

  it('leaves pauses out of the timeline', async () => {
    const { recorder, parts } = make()
    recorder.start()
    advance(3)
    await recorder.pause()
    advance(30) // paused time
    recorder.resume()
    advance(2)
    await recorder.stop()
    expect(parts.map((p) => [p.startSeconds, p.durationSeconds])).toEqual([
      [0, 3],
      [3, 2],
    ])
    expect(recorder.elapsedSeconds).toBeCloseTo(5)
  })

  it('stops by itself at the length limit', async () => {
    const onAutoStop = vi.fn()
    const { recorder, parts } = make({ partSeconds: 10, maxSeconds: 25, onAutoStop })
    recorder.start()
    advance(10)
    advance(10)
    advance(5)
    await vi.waitFor(() => expect(onAutoStop).toHaveBeenCalledWith('limit'))
    expect(recorder.state).toBe('stopped')
    expect(parts.map((p) => p.startSeconds)).toEqual([0, 10, 20])
    expect(parts[2].durationSeconds).toBeCloseTo(5)
  })
})

describe('recordClip', () => {
  it('returns one blob when stopped', async () => {
    const clip = recordClip(stream, 30, {
      now,
      createRecorder: (_s, mimeType) => new FakeRecorder(mimeType ?? 'audio/webm'),
    })
    advance(4)
    const blob = await clip.stop()
    expect(blob).not.toBeNull()
    expect(blob!.size).toBeGreaterThan(0)
  })

  it('ends at the clip limit', async () => {
    const onAutoStop = vi.fn()
    const clip = recordClip(stream, 5, {
      now,
      onAutoStop,
      createRecorder: (_s, mimeType) => new FakeRecorder(mimeType ?? 'audio/webm'),
    })
    advance(5)
    const blob = await clip.done
    expect(onAutoStop).toHaveBeenCalledWith('limit')
    expect(blob).not.toBeNull()
  })
})
