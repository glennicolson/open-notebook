import { describe, expect, it, vi } from 'vitest'

import { type ClipHandle, type ConversationPhase, VoiceConversation } from './conversation'

/** A scripted microphone: the test pushes levels; time moves 50 ms a frame. */
function setup(overrides: { ask?: (q: string) => Promise<string | null>; transcript?: string } = {}) {
  let onLevel: ((level: number, now: number) => void) | null = null
  let now = 0
  const phases: ConversationPhase[] = []
  const clips: { stopped: boolean; cancelled: boolean }[] = []
  let resolveSpeak: ((finished: boolean) => void) | null = null
  const deps = {
    openMic: vi.fn(async () => 'stream'),
    closeMic: vi.fn(),
    monitorLevel: vi.fn((_s: string, fn: (level: number, now: number) => void) => {
      onLevel = fn
      return () => {
        onLevel = null
      }
    }),
    startClip: vi.fn((): ClipHandle => {
      const clip = { stopped: false, cancelled: false }
      clips.push(clip)
      return {
        stop: async () => {
          clip.stopped = true
          return new Blob(['audio'])
        },
        cancel: () => {
          clip.cancelled = true
        },
      }
    }),
    transcribe: vi.fn(async () => overrides.transcript ?? 'what is in my notes'),
    ask: vi.fn(overrides.ask ?? (async () => 'Here is the answer.')),
    speak: vi.fn(
      () =>
        new Promise<boolean>((resolve) => {
          resolveSpeak = resolve
        }),
    ),
    stopSpeaking: vi.fn(() => {
      resolveSpeak?.(false)
      resolveSpeak = null
    }),
    onPhase: (phase: ConversationPhase) => phases.push(phase),
    onTranscript: vi.fn(),
    onError: vi.fn(),
  }
  const conversation = new VoiceConversation(deps, {
    vad: { minSpeechMs: 100, silenceMs: 300 },
    idleRestartMs: 2000,
    bargeInGraceMs: 200,
  })
  const feed = (level: number, ms: number) => {
    for (let t = 0; t < ms; t += 50) {
      now += 50
      onLevel?.(level, now)
    }
  }
  const flush = () => new Promise((resolve) => setTimeout(resolve, 0))
  return {
    conversation,
    deps,
    phases,
    clips,
    feed,
    flush,
    finishSpeaking: () => resolveSpeak?.(true),
  }
}

describe('VoiceConversation', () => {
  it('runs listen → transcribe → ask → speak → listen', async () => {
    const t = setup()
    await t.conversation.start()
    expect(t.conversation.currentPhase).toBe('listening')
    t.feed(0.003, 300)
    t.feed(0.3, 600)
    expect(t.conversation.currentPhase).toBe('hearing')
    t.feed(0.003, 400)
    await t.flush()
    expect(t.deps.transcribe).toHaveBeenCalledTimes(1)
    expect(t.deps.onTranscript).toHaveBeenCalledWith('what is in my notes')
    expect(t.deps.ask).toHaveBeenCalledWith('what is in my notes')
    expect(t.deps.speak).toHaveBeenCalledWith('Here is the answer.')
    expect(t.conversation.currentPhase).toBe('speaking')
    t.finishSpeaking()
    await t.flush()
    expect(t.conversation.currentPhase).toBe('listening')
    expect(t.phases).toEqual([
      'starting',
      'listening',
      'hearing',
      'transcribing',
      'thinking',
      'speaking',
      'listening',
    ])
  })

  it('stops speaking when the user talks over the reply (barge-in)', async () => {
    const t = setup()
    await t.conversation.start()
    t.feed(0.3, 300)
    t.feed(0.003, 400)
    await t.flush()
    expect(t.conversation.currentPhase).toBe('speaking')
    t.feed(0.003, 300) // past the grace period
    t.feed(0.3, 200)
    expect(t.deps.stopSpeaking).toHaveBeenCalled()
    expect(t.conversation.currentPhase).toBe('hearing')
    // The interrupting question is recorded and sent in turn.
    t.feed(0.003, 400)
    await t.flush()
    expect(t.deps.ask).toHaveBeenCalledTimes(2)
  })

  it('goes back to listening when nothing was understood', async () => {
    const t = setup({ transcript: '   ' })
    await t.conversation.start()
    t.feed(0.3, 300)
    t.feed(0.003, 400)
    await t.flush()
    expect(t.deps.ask).not.toHaveBeenCalled()
    expect(t.conversation.currentPhase).toBe('listening')
  })

  it('restarts a long silent recording so it never grows large', async () => {
    const t = setup()
    await t.conversation.start()
    t.feed(0.003, 2100)
    expect(t.deps.startClip).toHaveBeenCalledTimes(2)
    expect(t.clips[0].cancelled).toBe(true)
  })

  it('stop() closes the microphone and stops speaking', async () => {
    const t = setup()
    await t.conversation.start()
    t.conversation.stop()
    expect(t.deps.closeMic).toHaveBeenCalledWith('stream')
    expect(t.deps.stopSpeaking).toHaveBeenCalled()
    expect(t.conversation.currentPhase).toBe('off')
    expect(t.conversation.active).toBe(false)
  })

  it('reports a failure and turns itself off', async () => {
    const t = setup({
      ask: async () => {
        throw new Error('model down')
      },
    })
    await t.conversation.start()
    t.feed(0.3, 300)
    t.feed(0.003, 400)
    await t.flush()
    expect(t.deps.onError).toHaveBeenCalled()
    expect(t.conversation.currentPhase).toBe('error')
    expect(t.deps.closeMic).toHaveBeenCalled()
  })

  it('reports a refused microphone', async () => {
    const t = setup()
    t.deps.openMic.mockRejectedValueOnce(new DOMException('denied', 'NotAllowedError'))
    await t.conversation.start()
    expect(t.conversation.currentPhase).toBe('error')
    expect(t.deps.onError).toHaveBeenCalled()
  })
})
