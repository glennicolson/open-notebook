import { inflateRawSync } from 'node:zlib'

/**
 * Just enough of the ZIP format to check a download: the entries of an
 * archive, read from its central directory. No dependency is worth adding for
 * this; archives with ZIP64 records or encryption are not supported.
 */
export function readZip(buffer: Buffer): Map<string, Buffer> {
  const END_SIGNATURE = 0x06054b50
  let end = buffer.length - 22
  while (end >= 0 && buffer.readUInt32LE(end) !== END_SIGNATURE) end--
  if (end < 0) throw new Error('not a zip archive: no end-of-central-directory record')

  const count = buffer.readUInt16LE(end + 10)
  let offset = buffer.readUInt32LE(end + 16)
  const entries = new Map<string, Buffer>()
  for (let i = 0; i < count; i++) {
    if (buffer.readUInt32LE(offset) !== 0x02014b50) throw new Error('bad central directory entry')
    const method = buffer.readUInt16LE(offset + 10)
    const compressedSize = buffer.readUInt32LE(offset + 20)
    const nameLength = buffer.readUInt16LE(offset + 28)
    const extraLength = buffer.readUInt16LE(offset + 30)
    const commentLength = buffer.readUInt16LE(offset + 32)
    const localOffset = buffer.readUInt32LE(offset + 42)
    const name = buffer.toString('utf8', offset + 46, offset + 46 + nameLength)

    const localNameLength = buffer.readUInt16LE(localOffset + 26)
    const localExtraLength = buffer.readUInt16LE(localOffset + 28)
    const start = localOffset + 30 + localNameLength + localExtraLength
    const raw = buffer.subarray(start, start + compressedSize)
    entries.set(name, method === 0 ? Buffer.from(raw) : inflateRawSync(raw))

    offset += 46 + nameLength + extraLength + commentLength
  }
  return entries
}

/** Whether the bytes start like a SQLite 3 database file. */
export function isSqlite(buffer: Buffer): boolean {
  return buffer.subarray(0, 16).toString('latin1') === 'SQLite format 3\u0000'
}
