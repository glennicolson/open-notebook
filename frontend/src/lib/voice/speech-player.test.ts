import { describe, expect, it, vi } from 'vitest'

import { type AudioLike, SpeechPlayer } from './speech-player'

class FakeAudio implements AudioLike {
  static played: string[] = []
  static all: FakeAudio[] = []
  src = ''
  onended: (() => void) | null = null
  onerror: ((event?: unknown) => void) | null = null
  paused = false
  constructor() {
    FakeAudio.all.push(this)
  }
  play() {
    FakeAudio.played.push(this.src)
    return Promise.resolve()
  }
  pause() {
    this.paused = true
  }
  end() {
    this.onended?.()
  }
}

function makePlayer() {
  FakeAudio.played = []
  FakeAudio.all = []
  let n = 0
  const revoked: string[] = []
  const player = new SpeechPlayer(
    () => new FakeAudio(),
    () => `blob:${n++}`,
    (url) => revoked.push(url),
  )
  return { player, revoked }
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 0))

describe('SpeechPlayer', () => {
  it('plays pieces in order and fetches the next one while playing', async () => {
    const { player, revoked } = makePlayer()
    const fetched: string[] = []
    const fetchAudio = vi.fn(async (text: string) => {
      fetched.push(text)
      return new Blob([text])
    })
    const states: string[] = []
    player.subscribe((s) => states.push(s.state))

    const done = player.speak('msg-1', ['One.', 'Two.', 'Three.'], fetchAudio)
    await tick()
    expect(FakeAudio.played).toEqual(['blob:0'])
    // The second piece is requested before the first finished playing.
    expect(fetched).toEqual(['One.', 'Two.'])
    expect(player.isSpeaking('msg-1')).toBe(true)
    FakeAudio.all[0].end()
    await tick()
    FakeAudio.all[1].end()
    await tick()
    FakeAudio.all[2].end()
    expect(await done).toBe(true)
    expect(fetched).toEqual(['One.', 'Two.', 'Three.'])
    expect(states[0]).toBe('loading')
    expect(states.at(-1)).toBe('idle')
    expect(revoked.sort()).toEqual(['blob:0', 'blob:1', 'blob:2'])
  })

  it('stop() ends playback at once and aborts pending synthesis', async () => {
    const { player } = makePlayer()
    let aborted = false
    const fetchAudio = (text: string, signal: AbortSignal) =>
      new Promise<Blob>((resolve, reject) => {
        if (text === 'One.') return resolve(new Blob([text]))
        signal.addEventListener('abort', () => {
          aborted = true
          reject(new DOMException('aborted', 'AbortError'))
        })
      })
    const done = player.speak('msg', ['One.', 'Two.'], fetchAudio)
    await tick()
    player.stop()
    expect(await done).toBe(false)
    expect(aborted).toBe(true)
    expect(FakeAudio.all[0].paused).toBe(true)
    expect(player.getSnapshot()).toEqual({ state: 'idle', owner: null })
  })

  it('a new reply replaces the one speaking', async () => {
    const { player } = makePlayer()
    const fetchAudio = async (text: string) => new Blob([text])
    const first = player.speak('a', ['First.'], fetchAudio)
    await tick()
    const second = player.speak('b', ['Second.'], fetchAudio)
    expect(await first).toBe(false)
    await tick()
    expect(player.getSnapshot().owner).toBe('b')
    FakeAudio.all.at(-1)!.end()
    expect(await second).toBe(true)
  })

  it('reports a synthesis failure', async () => {
    const { player } = makePlayer()
    await expect(
      player.speak('x', ['Hi.'], async () => {
        throw new Error('tts down')
      }),
    ).rejects.toThrow('tts down')
    expect(player.isSpeaking()).toBe(false)
  })
})
