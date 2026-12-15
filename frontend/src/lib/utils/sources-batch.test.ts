import { describe, expect, it } from 'vitest'

import type { ConnectorFieldSpec } from '@/lib/api/sources-batch'
import {
  buildPastePayload,
  buildSelection,
  collectDroppedFiles,
  connectorDocsPath,
  fieldValuesToPayload,
  folderTagsFor,
  initialFieldValue,
  isSupportedUpload,
  missingSecrets,
  parseListInput,
  parseOAuthCallback,
  secretsToPayload,
  statusKey,
  togglePick,
  type DroppedEntry,
} from './sources-batch'

const spec = (overrides: Partial<ConnectorFieldSpec>): ConnectorFieldSpec => ({
  name: 'field',
  label: 'Field',
  kind: 'text',
  required: false,
  help: null,
  options: [],
  default: null,
  ...overrides,
})

describe('connector field values', () => {
  it('starts from the stored value, else the default, per kind', () => {
    expect(initialFieldValue(spec({ kind: 'bool', default: true }))).toBe(true)
    expect(initialFieldValue(spec({ kind: 'bool', default: true }), false)).toBe(false)
    expect(initialFieldValue(spec({ kind: 'list' }), ['a', 'b'])).toEqual(['a', 'b'])
    expect(initialFieldValue(spec({ kind: 'list' }))).toEqual([])
    expect(initialFieldValue(spec({ kind: 'number', default: 50 }))).toBe(50)
    expect(initialFieldValue(spec({ kind: 'url' }), 'https://docs.example.test')).toBe(
      'https://docs.example.test'
    )
    expect(initialFieldValue(spec({ kind: 'text' }))).toBe('')
  })

  it('splits list input on lines and commas', () => {
    expect(parseListInput('a, b\n c \n\n')).toEqual(['a', 'b', 'c'])
  })

  it('normalizes values for the API', () => {
    const specs = [
      spec({ name: 'base_url', kind: 'url' }),
      spec({ name: 'labels', kind: 'list' }),
      spec({ name: 'recursive', kind: 'bool' }),
      spec({ name: 'limit', kind: 'number' }),
      spec({ name: 'empty_limit', kind: 'number' }),
    ]
    expect(
      fieldValuesToPayload(specs, {
        base_url: '  https://paperless.example.test  ',
        labels: 'one\ntwo',
        recursive: true,
        limit: '25',
        empty_limit: '',
      })
    ).toEqual({
      base_url: 'https://paperless.example.test',
      labels: ['one', 'two'],
      recursive: true,
      limit: 25,
      empty_limit: null,
    })
  })
})

describe('write-only secrets', () => {
  const secretSpecs = [
    spec({ name: 'token', kind: 'password', required: true }),
    spec({ name: 'webhook_secret', kind: 'password' }),
  ]

  it('sends only the secrets the user typed', () => {
    expect(secretsToPayload(secretSpecs, { token: '  test-token  ', webhook_secret: '   ' })).toEqual({
      token: 'test-token',
    })
    // Blank everywhere: nothing is sent, so the server keeps what it stored.
    expect(secretsToPayload(secretSpecs, {})).toEqual({})
  })

  it('counts a required secret as present when it is stored', () => {
    expect(missingSecrets(secretSpecs, {}, {})).toEqual(['token'])
    expect(missingSecrets(secretSpecs, {}, { token: true })).toEqual([])
    expect(missingSecrets(secretSpecs, { token: 'test-token' }, {})).toEqual([])
  })
})

describe('connector browse selection', () => {
  it('ticks and unticks entries under their selection key', () => {
    let picks = togglePick({}, 'folder_ids', 'f1', true)
    picks = togglePick(picks, 'folder_ids', 'f1', true)
    picks = togglePick(picks, 'file_ids', 'x', true)
    expect(picks).toEqual({ folder_ids: ['f1'], file_ids: ['x'] })
    expect(togglePick(picks, 'folder_ids', 'f1', false)).toEqual({ folder_ids: [], file_ids: ['x'] })
  })

  it('merges ticked entries into the typed selection lists', () => {
    const specs = [
      spec({ name: 'folder_ids', kind: 'list' }),
      spec({ name: 'recursive', kind: 'bool' }),
    ]
    expect(
      buildSelection(specs, { folder_ids: 'typed', recursive: true }, { folder_ids: ['f1', 'typed'], page_ids: ['p1'] })
    ).toEqual({ folder_ids: ['typed', 'f1'], recursive: true, page_ids: ['p1'] })
  })
})

describe('buildPastePayload', () => {
  it('prefers the clipboard HTML', () => {
    expect(buildPastePayload('<h1>Hi</h1>', 'Hi', ' Notes ')).toEqual({ html: '<h1>Hi</h1>', title: 'Notes' })
  })

  it('falls back to the plain text as Markdown', () => {
    expect(buildPastePayload('', '# Hi', '')).toEqual({ markdown: '# Hi', title: null })
  })

  it('returns null when there is nothing to send', () => {
    expect(buildPastePayload('  ', '\n', 'Title')).toBeNull()
  })
})

describe('folder drops', () => {
  it('tags a file with each folder level it was in', () => {
    expect(folderTagsFor('Research/2024/paper.pdf')).toEqual(['Research', 'Research/2024'])
    expect(folderTagsFor('paper.pdf')).toEqual([])
  })

  it('knows the supported extensions, case-insensitively', () => {
    expect(isSupportedUpload('Scan.HEIC')).toBe(true)
    expect(isSupportedUpload('book.azw3')).toBe(true)
    expect(isSupportedUpload('archive.exe')).toBe(false)
  })

  const fileEntry = (name: string): DroppedEntry => ({
    isFile: true,
    isDirectory: false,
    name,
    file: (success) => success(new File(['x'], name)),
  })
  // Returns the children in two batches, as browsers do, then an empty one.
  const dirEntry = (name: string, children: DroppedEntry[]): DroppedEntry => ({
    isFile: false,
    isDirectory: true,
    name,
    createReader: () => {
      const batches = [children.slice(0, 1), children.slice(1), []]
      return { readEntries: (success) => success(batches.shift() ?? []) }
    },
  })

  it('walks folders recursively and keeps each path', async () => {
    const tree = dirEntry('Research', [
      fileEntry('intro.md'),
      dirEntry('2024', [fileEntry('paper.pdf'), fileEntry('tool.exe')]),
      fileEntry('.DS_Store'),
      dirEntry('.git', [fileEntry('config.txt')]),
    ])
    const { files, skipped } = await collectDroppedFiles([tree, fileEntry('loose.txt')])
    // Breadth first; hidden files and folders are left out.
    expect(files.map((item) => item.path)).toEqual([
      'loose.txt',
      'Research/intro.md',
      'Research/2024/paper.pdf',
    ])
    expect(files.map((item) => folderTagsFor(item.path))).toEqual([
      [],
      ['Research'],
      ['Research', 'Research/2024'],
    ])
    expect(skipped).toEqual(['Research/2024/tool.exe'])
    expect(files[0].file).toBeInstanceOf(File)
  })

  it('stops at the limit and reports the rest as skipped', async () => {
    const { files, skipped } = await collectDroppedFiles(
      [fileEntry('a.txt'), fileEntry('b.txt'), fileEntry('c.txt')],
      2
    )
    expect(files.map((item) => item.path)).toEqual(['a.txt', 'b.txt'])
    expect(skipped).toEqual(['c.txt'])
  })
})

describe('parseOAuthCallback', () => {
  it('reads the code and state', () => {
    expect(parseOAuthCallback(new URLSearchParams('code=test-code&state=test-state'))).toEqual({
      kind: 'code',
      code: 'test-code',
      state: 'test-state',
    })
  })

  it('reports the provider error, with its description', () => {
    expect(
      parseOAuthCallback(new URLSearchParams('error=access_denied&error_description=User+said+no&state=s'))
    ).toEqual({ kind: 'error', error: 'access_denied: User said no' })
    expect(parseOAuthCallback(new URLSearchParams('error=access_denied'))).toEqual({
      kind: 'error',
      error: 'access_denied',
    })
  })

  it('flags a callback without code or state', () => {
    expect(parseOAuthCallback(new URLSearchParams('code=only'))).toEqual({ kind: 'missing' })
    expect(parseOAuthCallback(new URLSearchParams(''))).toEqual({ kind: 'missing' })
  })
})

describe('labels and links', () => {
  it('maps known statuses to translation keys', () => {
    expect(statusKey('needs_auth')).toBe('sourcesBatch.statusNeedsAuth')
    expect(statusKey('crawl')).toBe('sourcesBatch.originCrawl')
    expect(statusKey('something-new')).toBeNull()
    expect(statusKey(null)).toBeNull()
  })

  it('links to the connector setup section', () => {
    expect(connectorDocsPath('notion')).toMatch(/connectors\.md#notion$/)
    expect(connectorDocsPath('')).toMatch(/connectors\.md$/)
  })
})
