// Backup & restore types (see api/routers/backup.py).
// Derived from the API schema: see src/lib/api/schema.ts.
import type { ApiResponse } from '@/lib/api/schema'

export type BackupInfo = ApiResponse<'BackupResponse'>

export type BackupJobResponse = ApiResponse<'BackupJobResponse'>

export type RestoreResult = ApiResponse<'RestoreResponse'>

/** Where a restore reads from: a backup already on the server, or an upload. */
export type RestoreSource =
  | { kind: 'server'; name: string }
  | { kind: 'file'; file: File }
