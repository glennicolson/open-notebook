import { describe, expect, it } from 'vitest'

import { rmsLevel, VoiceActivityDetector } from './vad'

/** Feed `level` every 50 ms from `from` for `ms`; collect events. */
function feed(vad: VoiceActivityDetector, level: number, from: number, ms: number) {
  const events: { event: string; at: number }[] = []
  for (let t = from; t < from + ms; t += 50) {
    const event = vad.process(level, t)
    if (event) events.push({ event, at: t })
  }
  return events
}

describe('rmsLevel', () => {
  it('is the root mean square', () => {
    expect(rmsLevel([0.5, -0.5, 0.5, -0.5])).toBeCloseTo(0.5)
    expect(rmsLevel([])).toBe(0)
  })
})

describe('VoiceActivityDetector', () => {
  it('starts after sustained speech and ends after silence', () => {
    const vad = new VoiceActivityDetector({ minSpeechMs: 150, silenceMs: 600 })
    expect(feed(vad, 0.004, 0, 1000)).toEqual([])
    const start = feed(vad, 0.2, 1000, 400)
    expect(start).toEqual([{ event: 'speech-start', at: 1150 }])
    expect(vad.speaking).toBe(true)
    expect(vad.speechStartedAt).toBe(1000)
    // A short pause inside speech does not end it
    expect(feed(vad, 0.003, 1400, 300)).toEqual([])
    expect(feed(vad, 0.2, 1700, 200)).toEqual([])
    const end = feed(vad, 0.003, 1900, 1000)
    expect(end).toEqual([{ event: 'speech-end', at: 2500 }])
    expect(vad.speaking).toBe(false)
  })

  it('ignores a click shorter than the minimum speech time', () => {
    const vad = new VoiceActivityDetector({ minSpeechMs: 200 })
    feed(vad, 0.004, 0, 500)
    expect(feed(vad, 0.5, 500, 100)).toEqual([])
    expect(feed(vad, 0.004, 600, 500)).toEqual([])
    expect(vad.speaking).toBe(false)
  })

  it('follows a noisy room so steady noise is not speech', () => {
    const vad = new VoiceActivityDetector({ minStartLevel: 0.01, floorAdapt: 0.2 })
    // Noise just under the starting threshold raises the floor...
    feed(vad, 0.009, 0, 3000)
    expect(vad.noiseFloor).toBeGreaterThan(0.008)
    // ...so the same noise a little louder is still not speech.
    expect(feed(vad, 0.02, 3000, 1000)).toEqual([])
    // Real speech, well above the floor, is.
    expect(feed(vad, 0.2, 4000, 400).map((e) => e.event)).toEqual(['speech-start'])
  })

  it('reset forgets the current speech', () => {
    const vad = new VoiceActivityDetector({ minSpeechMs: 50 })
    feed(vad, 0.3, 0, 200)
    expect(vad.speaking).toBe(true)
    vad.reset()
    expect(vad.speaking).toBe(false)
    expect(vad.speechStartedAt).toBeNull()
  })
})
