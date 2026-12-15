import { describe, expect, it, vi } from 'vitest'

import { UploadQueue } from './upload-queue'

describe('UploadQueue', () => {
  it('uploads in order, one at a time', async () => {
    const order: number[] = []
    let concurrent = 0
    let maxConcurrent = 0
    const queue = new UploadQueue<number>({
      upload: async (n) => {
        concurrent++
        maxConcurrent = Math.max(maxConcurrent, concurrent)
        await new Promise((resolve) => setTimeout(resolve, 1))
        order.push(n)
        concurrent--
      },
    })
    queue.add(0)
    queue.add(1)
    queue.add(2)
    const state = await queue.drain()
    expect(order).toEqual([0, 1, 2])
    expect(maxConcurrent).toBe(1)
    expect(state).toEqual({ pending: 0, uploaded: 3, failed: 0, active: false })
  })

  it('retries a failed upload, then gives up and carries on', async () => {
    const sleep = vi.fn(async () => undefined)
    const onFailed = vi.fn()
    let flaky = 0
    const queue = new UploadQueue<string>({
      attempts: 3,
      sleep,
      onFailed,
      upload: async (item) => {
        if (item === 'flaky' && flaky++ < 2) throw new Error('offline')
        if (item === 'broken') throw new Error('rejected')
      },
    })
    queue.add('flaky')
    queue.add('broken')
    queue.add('fine')
    const state = await queue.drain()
    expect(state.uploaded).toBe(2)
    expect(state.failed).toBe(1)
    expect(onFailed).toHaveBeenCalledWith('broken', expect.any(Error))
    // two retries for "flaky", two for "broken"
    expect(sleep).toHaveBeenCalledTimes(4)
  })

  it('drain() on an empty queue resolves at once', async () => {
    const queue = new UploadQueue<number>({ upload: async () => undefined })
    expect((await queue.drain()).uploaded).toBe(0)
  })
})
