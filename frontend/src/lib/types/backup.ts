// Backup & restore types (see api/routers/backup.py)

export interface BackupInfo {
  name: string
  size: number
  created_at: string | null
  app_version: string | null
  schema_version: number | null
  counts: Record<string, number>
  file_count: number
  label: string | null
  valid: boolean
  error: string | null
}

export interface BackupJobResponse {
  job_id: string
  status: string
}

export interface RestoreResult {
  backup_name: string
  schema_version_before: number | null
  schema_version_after: number | null
  tables_restored: number
  records_restored: number
  files_restored: number
  safety_backup: string | null
  credential_count: number
  credentials_readable: boolean | null
  interrupted_jobs: number
  warnings: string[]
}

/** Where a restore reads from: a backup already on the server, or an upload. */
export type RestoreSource =
  | { kind: 'server'; name: string }
  | { kind: 'file'; file: File }
