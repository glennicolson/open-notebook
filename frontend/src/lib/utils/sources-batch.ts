// Pure helpers for connectors, rich paste, folder drops and the OAuth
// callback. Kept free of React so they can be unit tested on their own.

import type { ConnectorFieldSpec, PasteRequest } from '@/lib/api/sources-batch'

/**
 * User guide page with one setup section per connector (`docs_anchor`).
 * Points at this fork's branch: the page does not exist upstream.
 */
export const CONNECTORS_DOCS_URL =
  'https://github.com/glennicolson/open-notebook/blob/feat/twenty-recommendations/docs/3-USER-GUIDE/connectors.md'

export function connectorDocsUrl(anchor?: string | null): string {
  return anchor ? `${CONNECTORS_DOCS_URL}#${anchor}` : CONNECTORS_DOCS_URL
}

const STATUS_KEYS: Record<string, string> = {
  new: 'sourcesBatch.statusNew',
  needs_auth: 'sourcesBatch.statusNeedsAuth',
  ok: 'sourcesBatch.statusOk',
  error: 'sourcesBatch.statusError',
  never: 'sourcesBatch.statusNever',
  partial: 'sourcesBatch.statusPartial',
  refused: 'collab.jobs.statusRefused',
  unchanged: 'sourcesBatch.statusUnchanged',
  updated: 'sourcesBatch.statusUpdated',
  url: 'sourcesBatch.originUrl',
  crawl: 'sourcesBatch.originCrawl',
  connector: 'sourcesBatch.originConnector',
}

/** Translation key for a status or origin kind the API sends; null when unknown. */
export function statusKey(status?: string | null): string | null {
  return status ? (STATUS_KEYS[status] ?? null) : null
}

export type FieldValue = string | boolean | number | string[] | null | undefined
export type FieldValues = Record<string, FieldValue>

/** The initial value of a form field: the stored value, else the default. */
export function initialFieldValue(spec: ConnectorFieldSpec, stored?: unknown): FieldValue {
  const value = stored !== undefined && stored !== null ? stored : spec.default
  if (spec.kind === 'bool') return value === true
  if (spec.kind === 'list') return Array.isArray(value) ? value.map(String) : []
  if (spec.kind === 'number') return typeof value === 'number' ? value : value ? Number(value) : ''
  return value === undefined || value === null ? '' : String(value)
}

/** One list entry per line or comma. */
export function parseListInput(text: string): string[] {
  return text
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter(Boolean)
}

/** Values of non-secret fields, normalized for the API. */
export function fieldValuesToPayload(
  specs: ConnectorFieldSpec[],
  values: FieldValues
): Record<string, unknown> {
  const payload: Record<string, unknown> = {}
  for (const spec of specs) {
    const value = values[spec.name]
    if (spec.kind === 'bool') payload[spec.name] = value === true
    else if (spec.kind === 'list')
      payload[spec.name] = Array.isArray(value) ? value : parseListInput(String(value ?? ''))
    else if (spec.kind === 'number')
      payload[spec.name] = value === '' || value === undefined || value === null ? null : Number(value)
    else payload[spec.name] = typeof value === 'string' ? value.trim() : value ?? ''
  }
  return payload
}

/**
 * Secrets are write-only: only fields the user typed are sent. A blank field
 * keeps the stored value on the server.
 */
export function secretsToPayload(
  specs: ConnectorFieldSpec[],
  values: Record<string, string>
): Record<string, string> {
  const payload: Record<string, string> = {}
  for (const spec of specs) {
    const value = (values[spec.name] ?? '').trim()
    if (value) payload[spec.name] = value
  }
  return payload
}

/** Required secret fields still missing: not typed and not stored. */
export function missingSecrets(
  specs: ConnectorFieldSpec[],
  values: Record<string, string>,
  stored: Record<string, boolean> = {}
): string[] {
  return specs
    .filter((spec) => spec.required && !(values[spec.name] ?? '').trim() && !stored[spec.name])
    .map((spec) => spec.name)
}

/** Add or remove a picked entry id under its selection key. */
export function togglePick(
  selection: Record<string, string[]>,
  key: string,
  id: string,
  picked: boolean
): Record<string, string[]> {
  const current = selection[key] ?? []
  const next = picked
    ? Array.from(new Set([...current, id]))
    : current.filter((item) => item !== id)
  return { ...selection, [key]: next }
}

/**
 * The sync's selection: the typed selection fields, with the entries ticked
 * in the browser added to the list each one is selectable as.
 */
export function buildSelection(
  specs: ConnectorFieldSpec[],
  values: FieldValues,
  picks: Record<string, string[]>
): Record<string, unknown> {
  const selection = fieldValuesToPayload(specs, values)
  for (const [key, ids] of Object.entries(picks)) {
    if (ids.length === 0) continue
    const typed = Array.isArray(selection[key]) ? (selection[key] as string[]) : []
    selection[key] = Array.from(new Set([...typed, ...ids]))
  }
  return selection
}

/**
 * The paste request: clipboard HTML when there is some (headings and links
 * survive), else the plain text as Markdown.
 */
export function buildPastePayload(html: string, text: string, title: string): PasteRequest | null {
  const cleanTitle = title.trim() || null
  if (html.trim()) return { html, title: cleanTitle }
  if (text.trim()) return { markdown: text, title: cleanTitle }
  return null
}

// --- folder drops ----------------------------------------------------------

/** File types the source pipeline can read (same list as the upload field). */
export const SUPPORTED_UPLOAD_EXTENSIONS = [
  '.pdf', '.doc', '.docx', '.pptx', '.ppt', '.xlsx', '.xls', '.odt', '.ods', '.odp',
  '.txt', '.md', '.epub', '.mp4', '.avi', '.mov', '.wmv', '.mp3', '.wav', '.m4a',
  '.aac', '.jpg', '.jpeg', '.png', '.tiff', '.tif', '.html', '.htm', '.webp', '.heic',
  '.heif', '.gif', '.bmp', '.mobi', '.azw', '.azw3',
]

export const MAX_FOLDER_FILES = 200

export function isSupportedUpload(name: string): boolean {
  const lower = name.toLowerCase()
  return SUPPORTED_UPLOAD_EXTENSIONS.some((ext) => lower.endsWith(ext))
}

/**
 * Tags for a file from its folders: "Research/2024/paper.pdf" gives
 * ["Research", "Research/2024"], so each level can be filtered on.
 */
export function folderTagsFor(relativePath: string): string[] {
  const folders = relativePath.split('/').filter(Boolean).slice(0, -1)
  return folders.map((_, index) => folders.slice(0, index + 1).join('/'))
}

/** Minimal shape of the File System Entry API, so tests can fake it. */
export interface DroppedEntry {
  isFile: boolean
  isDirectory: boolean
  name: string
  file?: (success: (file: File) => void, failure?: (error: unknown) => void) => void
  createReader?: () => {
    readEntries: (success: (entries: DroppedEntry[]) => void, failure?: (error: unknown) => void) => void
  }
}

export interface DroppedFile {
  file: File
  path: string
}

function readAll(entry: DroppedEntry): Promise<DroppedEntry[]> {
  const reader = entry.createReader?.()
  if (!reader) return Promise.resolve([])
  const all: DroppedEntry[] = []
  // readEntries returns results in batches until an empty batch.
  return new Promise((resolve, reject) => {
    const next = () =>
      reader.readEntries((batch) => {
        if (batch.length === 0) resolve(all)
        else {
          all.push(...batch)
          next()
        }
      }, reject)
    next()
  })
}

function fileOf(entry: DroppedEntry): Promise<File> {
  return new Promise((resolve, reject) => entry.file?.(resolve, reject))
}

/**
 * Every supported file under the dropped entries, with its path from the
 * dropped folder ("Folder/sub/file.pdf"). Hidden files and folders are
 * skipped; stops at `limit` files.
 */
export async function collectDroppedFiles(
  entries: DroppedEntry[],
  limit = MAX_FOLDER_FILES
): Promise<{ files: DroppedFile[]; skipped: string[] }> {
  const files: DroppedFile[] = []
  const skipped: string[] = []
  const queue: { entry: DroppedEntry; prefix: string }[] = entries.map((entry) => ({
    entry,
    prefix: '',
  }))
  while (queue.length > 0) {
    const { entry, prefix } = queue.shift()!
    if (entry.name.startsWith('.')) continue
    const path = prefix ? `${prefix}/${entry.name}` : entry.name
    if (entry.isDirectory) {
      for (const child of await readAll(entry)) queue.push({ entry: child, prefix: path })
    } else if (entry.isFile) {
      if (!isSupportedUpload(entry.name)) {
        skipped.push(path)
      } else if (files.length >= limit) {
        skipped.push(path)
      } else {
        files.push({ file: await fileOf(entry), path })
      }
    }
  }
  return { files, skipped }
}

// --- OAuth callback ---------------------------------------------------------

export type OAuthCallback =
  | { kind: 'code'; code: string; state: string }
  | { kind: 'error'; error: string }
  | { kind: 'missing' }

/** Read what the provider put in the callback URL. */
export function parseOAuthCallback(params: URLSearchParams): OAuthCallback {
  const error = params.get('error')
  if (error) {
    const description = params.get('error_description')
    return { kind: 'error', error: description ? `${error}: ${description}` : error }
  }
  const code = params.get('code')
  const state = params.get('state')
  if (code && state) return { kind: 'code', code, state }
  return { kind: 'missing' }
}
