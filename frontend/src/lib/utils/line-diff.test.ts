import { describe, expect, it } from 'vitest'

import { diffLines, splitLines } from './line-diff'

const ops = (before: string, after: string) =>
  diffLines(before, after).lines.map(line => `${line.op === 'add' ? '+' : line.op === 'remove' ? '-' : ' '}${line.text}`)

describe('splitLines', () => {
  it('treats empty input as no lines and ignores one trailing newline', () => {
    expect(splitLines('')).toEqual([])
    expect(splitLines(null)).toEqual([])
    expect(splitLines('a\nb\n')).toEqual(['a', 'b'])
    expect(splitLines('a\r\nb\rc')).toEqual(['a', 'b', 'c'])
  })
})

describe('diffLines', () => {
  it('finds nothing to change in identical texts', () => {
    const diff = diffLines('one\ntwo', 'one\ntwo')
    expect(diff.added).toBe(0)
    expect(diff.removed).toBe(0)
    expect(diff.truncated).toBe(false)
    expect(diff.lines.every(line => line.op === 'equal')).toBe(true)
  })

  it('marks added, removed and changed lines', () => {
    expect(ops('a\nb\nc', 'a\nc\nd')).toEqual([' a', '-b', ' c', '+d'])
    expect(ops('title\nold line\nend', 'title\nnew line\nend')).toEqual([' title', '-old line', '+new line', ' end'])
    const diff = diffLines('a\nb\nc', 'a\nc\nd')
    expect(diff.added).toBe(1)
    expect(diff.removed).toBe(1)
  })

  it('handles one side being empty', () => {
    expect(ops('', 'x\ny')).toEqual(['+x', '+y'])
    expect(ops('x\ny', '')).toEqual(['-x', '-y'])
  })

  it('keeps the minimal edit across a longer text', () => {
    const before = ['# Report', 'Intro', 'Section A', 'Detail 1', 'Section B', 'Outro'].join('\n')
    const after = ['# Report', 'Intro', 'Section B', 'Detail 2', 'Outro', 'Appendix'].join('\n')
    const diff = diffLines(before, after)
    expect(diff.removed).toBe(2)
    expect(diff.added).toBe(2)
    const equal = diff.lines.filter(line => line.op === 'equal').map(line => line.text)
    expect(equal).toEqual(['# Report', 'Intro', 'Section B', 'Outro'])
  })

  it('numbers lines on both sides', () => {
    const diff = diffLines('a\nb', 'z\na\nb')
    expect(diff.lines[0]).toEqual({ op: 'add', text: 'z', newNumber: 1 })
    expect(diff.lines[1]).toEqual({ op: 'equal', text: 'a', oldNumber: 1, newNumber: 2 })
    expect(diff.lines[2]).toEqual({ op: 'equal', text: 'b', oldNumber: 2, newNumber: 3 })
  })

  it('caps the number of lines compared', () => {
    const many = Array.from({ length: 30 }, (_, index) => `line ${index}`).join('\n')
    const diff = diffLines(many, `${many}\nextra`, 10)
    expect(diff.truncated).toBe(true)
    expect(diff.lines).toHaveLength(10)
    expect(diff.added).toBe(0)
  })

  it('stays fast at the default cap', () => {
    const before = Array.from({ length: 2000 }, (_, index) => `a${index % 7}`).join('\n')
    const after = Array.from({ length: 2000 }, (_, index) => `a${index % 5}`).join('\n')
    const start = Date.now()
    const diff = diffLines(before, after)
    expect(Date.now() - start).toBeLessThan(5000)
    expect(diff.lines.filter(line => line.op !== 'add').length).toBe(2000)
  })
})
