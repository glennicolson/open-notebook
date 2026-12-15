import { describe, expect, it } from 'vitest'

import { splitForSpeech, toSpeakableText } from './speech-text'

describe('toSpeakableText', () => {
  it('drops citations, code and Markdown syntax but keeps the words', () => {
    const markdown = [
      '## Findings',
      '',
      'The **moon** landing was in 1969 [source:abc123] [1].',
      '- First item',
      '- See [the report](https://example.com/report)',
      '',
      '```python',
      'print("hidden")',
      '```',
      'Visit https://example.com for more.',
    ].join('\n')
    const text = toSpeakableText(markdown)
    expect(text).toBe(
      'Findings. The moon landing was in 1969. First item. See the report. Visit for more.',
    )
  })

  it('removes thinking blocks', () => {
    expect(toSpeakableText('<think>secret plan</think>Hello')).toBe('Hello.')
  })
})

describe('splitForSpeech', () => {
  it('keeps the first piece short and groups sentences up to the limit', () => {
    const text = 'One two three. Four five six. Seven eight nine. Ten eleven twelve.'
    const pieces = splitForSpeech(text, 40, 20)
    expect(pieces[0]).toBe('One two three.')
    expect(pieces.every((piece) => piece.length <= 40)).toBe(true)
    expect(pieces.join(' ')).toBe(text)
  })

  it('cuts a very long sentence at spaces', () => {
    const sentence = Array.from({ length: 50 }, (_, i) => `word${i}`).join(' ')
    const pieces = splitForSpeech(sentence, 60, 30)
    expect(pieces.length).toBeGreaterThan(3)
    expect(pieces[0].length).toBeLessThanOrEqual(30)
    expect(pieces.every((piece) => piece.length <= 60)).toBe(true)
    expect(pieces.join(' ')).toBe(sentence)
  })

  it('returns nothing for empty text', () => {
    expect(splitForSpeech('   ')).toEqual([])
  })
})
