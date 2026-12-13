import { describe, expect, it } from 'vitest'
import { filenameFromContentDisposition, formatBytes, safeFilename } from './download'

describe('filenameFromContentDisposition', () => {
  it('reads a quoted file name', () => {
    expect(filenameFromContentDisposition('attachment; filename="My notebook.zip"')).toBe('My notebook.zip')
  })

  it('reads a bare file name', () => {
    expect(filenameFromContentDisposition('attachment; filename=notebook.zip')).toBe('notebook.zip')
  })

  it('prefers the encoded form, which carries non-ASCII names', () => {
    expect(
      filenameFromContentDisposition(
        `attachment; filename="notebook.zip"; filename*=UTF-8''Caf%C3%A9%20notes.zip`
      )
    ).toBe('Café notes.zip')
  })

  it('returns null when there is no usable header', () => {
    expect(filenameFromContentDisposition(undefined)).toBeNull()
    expect(filenameFromContentDisposition('attachment')).toBeNull()
  })
})

describe('safeFilename', () => {
  it('replaces characters file systems reject', () => {
    expect(safeFilename('Q1/Q2: plans?')).toBe('Q1_Q2_ plans_')
  })

  it('falls back when nothing usable is left', () => {
    expect(safeFilename('   ', 'notebook')).toBe('notebook')
  })
})

describe('formatBytes', () => {
  it('formats sizes with a unit', () => {
    expect(formatBytes(0)).toBe('0 B')
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(1536)).toBe('1.5 KB')
    expect(formatBytes(5 * 1024 * 1024)).toBe('5.0 MB')
  })
})
