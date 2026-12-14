'use client'

import { useId, useRef, useState } from 'react'
import { Archive, Download, KeyRound, Loader2, RotateCcw, Trash2, Upload } from 'lucide-react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Badge } from '@/components/ui/badge'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import {
  useBackups,
  useCreateBackup,
  useDeleteBackup,
  useDownloadBackup,
  useRestoreBackup,
} from '@/lib/hooks/use-backup'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useAuthStore } from '@/lib/stores/auth-store'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { formatBytes } from '@/lib/utils/download'
import { BackupInfo, RestoreResult, RestoreSource } from '@/lib/types/backup'

const formatDate = (value: string | null, language: string) => {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toLocaleString(language)
}

export function BackupRestoreCard() {
  const { t, language } = useTranslation()
  const labelId = useId()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [label, setLabel] = useState('')
  const [restoreSource, setRestoreSource] = useState<RestoreSource | null>(null)
  const [deleteName, setDeleteName] = useState<string | null>(null)

  const { data: backups, isLoading, isError } = useBackups()
  const createBackup = useCreateBackup()
  const deleteBackup = useDeleteBackup()
  const downloadBackup = useDownloadBackup()

  const handleCreate = () => {
    createBackup.mutate(label.trim() || undefined, {
      onSuccess: () => setLabel(''),
    })
  }

  const handleFileChosen = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    // Reset so choosing the same file again fires another change event.
    event.target.value = ''
    if (file) setRestoreSource({ kind: 'file', file })
  }

  const handleDeleteConfirm = () => {
    if (!deleteName) return
    deleteBackup.mutate(deleteName, {
      onSettled: () => setDeleteName(null),
    })
  }

  const renderCounts = (backup: BackupInfo) =>
    t('backup.counts', {
      notebooks: backup.counts?.notebooks ?? 0,
      sources: backup.counts?.sources ?? 0,
      notes: backup.counts?.notes ?? 0,
      chats: backup.counts?.chat_sessions ?? 0,
      files: backup.file_count ?? backup.counts?.files ?? 0,
    })

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Archive className="h-5 w-5" aria-hidden />
            {t('backup.title')}
          </CardTitle>
          <CardDescription>{t('backup.description')}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          <p className="flex items-start gap-2 rounded-md border bg-warn-tint p-3 text-sm">
            <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-warn" aria-hidden />
            <span>{t('backup.credentialsNote')}</span>
          </p>

          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1 space-y-2">
              <Label htmlFor={labelId}>{t('backup.labelField')}</Label>
              <Input
                id={labelId}
                value={label}
                onChange={(event) => setLabel(event.target.value)}
                placeholder={t('backup.labelPlaceholder')}
                autoComplete="off"
                maxLength={80}
                disabled={createBackup.isPending}
              />
            </div>
            <Button onClick={handleCreate} disabled={createBackup.isPending}>
              {createBackup.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" aria-hidden />
                  {t('common.creating')}
                </>
              ) : (
                <>
                  <Archive className="h-4 w-4 mr-2" aria-hidden />
                  {t('backup.create')}
                </>
              )}
            </Button>
            <Button variant="outline" onClick={() => fileInputRef.current?.click()}>
              <Upload className="h-4 w-4 mr-2" aria-hidden />
              {t('backup.restoreFromFile')}
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".tar.gz,.tgz,application/gzip,application/x-gzip"
              className="sr-only"
              tabIndex={-1}
              aria-label={t('backup.restoreFromFile')}
              onChange={handleFileChosen}
            />
          </div>

          <div className="space-y-3">
            <h3 className="text-sm font-medium">{t('backup.listTitle')}</h3>
            {isLoading ? (
              <div className="flex justify-center py-6">
                <LoadingSpinner />
              </div>
            ) : isError ? (
              <p className="text-sm text-destructive" role="alert">{t('backup.loadFailed')}</p>
            ) : !backups || backups.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('backup.empty')}</p>
            ) : (
              <ul className="space-y-2">
                {backups.map((backup, index) => {
                  // Names the row's buttons for assistive tech ("Delete, <backup name>").
                  const nameId = `${labelId}-backup-${index}`
                  return (
                  <li
                    key={backup.name}
                    className="flex flex-col gap-3 rounded-md border p-3 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span id={nameId} className="font-mono text-xs break-all">{backup.name}</span>
                        {backup.label && <Badge variant="secondary">{backup.label}</Badge>}
                        {!backup.valid && <Badge variant="destructive">{t('backup.invalid')}</Badge>}
                      </div>
                      <p className="text-xs text-muted-foreground">
                        {[formatDate(backup.created_at, language), formatBytes(backup.size)]
                          .filter(Boolean)
                          .join(' · ')}
                      </p>
                      {backup.valid ? (
                        <p className="text-xs text-muted-foreground">{renderCounts(backup)}</p>
                      ) : (
                        backup.error && <p className="text-xs text-destructive">{backup.error}</p>
                      )}
                    </div>
                    <div className="flex shrink-0 gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        aria-describedby={nameId}
                        onClick={() => downloadBackup.mutate(backup.name)}
                        disabled={downloadBackup.isPending && downloadBackup.variables === backup.name}
                      >
                        {downloadBackup.isPending && downloadBackup.variables === backup.name ? (
                          <Loader2 className="h-4 w-4 mr-2 animate-spin" aria-hidden />
                        ) : (
                          <Download className="h-4 w-4 mr-2" aria-hidden />
                        )}
                        {t('common.download')}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        aria-describedby={nameId}
                        onClick={() => setRestoreSource({ kind: 'server', name: backup.name })}
                        disabled={!backup.valid}
                      >
                        <RotateCcw className="h-4 w-4 mr-2" aria-hidden />
                        {t('backup.restore')}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-destructive hover:text-destructive"
                        aria-describedby={nameId}
                        onClick={() => setDeleteName(backup.name)}
                      >
                        <Trash2 className="h-4 w-4 mr-2" aria-hidden />
                        {t('common.delete')}
                      </Button>
                    </div>
                  </li>
                  )
                })}
              </ul>
            )}
          </div>
        </CardContent>
      </Card>

      {restoreSource && (
        <RestoreDialog source={restoreSource} onClose={() => setRestoreSource(null)} />
      )}

      <ConfirmDialog
        open={deleteName !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteName(null)
        }}
        title={t('backup.deleteTitle')}
        description={t('backup.deleteConfirm', { name: deleteName ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        onConfirm={handleDeleteConfirm}
        isLoading={deleteBackup.isPending}
      />
    </>
  )
}

interface RestoreDialogProps {
  source: RestoreSource
  onClose: () => void
}

/**
 * Restoring replaces everything, so nothing is sent until the user has ticked
 * the acknowledgement. Mounted per restore, so its state starts clean.
 */
function RestoreDialog({ source, onClose }: RestoreDialogProps) {
  const { t } = useTranslation()
  const checkboxId = useId()
  const [acknowledged, setAcknowledged] = useState(false)
  const [result, setResult] = useState<RestoreResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [currentPassword, setCurrentPassword] = useState('')
  // While a login is set the server wants its password again: a browser left
  // signed in must not be enough to replace every record.
  const needsPassword = useAuthStore((state) => state.authRequired) === true
  const restore = useRestoreBackup()

  const sourceName = source.kind === 'server' ? source.name : source.file.name

  const handleRestore = () => {
    if (!acknowledged || (needsPassword && !currentPassword)) return
    setError(null)
    restore.mutate(
      // `force` is what lets the server replace a non-empty database; it is
      // only ever sent from here, after the acknowledgement.
      { source, force: true, currentPassword: needsPassword ? currentPassword : undefined },
      {
        onSuccess: (data) => setResult(data),
        onError: (err: unknown) =>
          setError(getApiErrorMessage(err, (key) => t(key), 'backup.restoreFailed')),
      }
    )
  }

  const handleOpenChange = (open: boolean) => {
    // A restore in flight cannot be cancelled from here; keep the dialog up.
    if (!open && !restore.isPending) onClose()
  }

  return (
    <Dialog open onOpenChange={handleOpenChange}>
      <DialogContent className="sm:max-w-[520px]">
        {result ? (
          <>
            <DialogHeader>
              <DialogTitle>{t('backup.restoreDone')}</DialogTitle>
              <DialogDescription>{t('backup.restoreSource', { name: result.backup_name })}</DialogDescription>
            </DialogHeader>
            <div className="space-y-2 text-sm" data-testid="restore-result">
              <p>{t('backup.resultRecords', { count: result.records_restored })}</p>
              <p>{t('backup.resultFiles', { count: result.files_restored })}</p>
              <p>
                {result.safety_backup
                  ? t('backup.resultSafetyBackup', { name: result.safety_backup })
                  : t('backup.resultNoSafetyBackup')}
              </p>
              {result.interrupted_jobs > 0 && (
                <p>{t('backup.resultInterruptedJobs', { count: result.interrupted_jobs })}</p>
              )}
              {result.credentials_readable === false && (
                <p className="rounded-md border bg-warn-tint p-3" role="alert">
                  {t('backup.resultCredentialsUnreadable', { count: result.credential_count })}
                </p>
              )}
              {result.warnings.length > 0 && (
                <div className="rounded-md border bg-warn-tint p-3">
                  <p className="font-medium">{t('common.warning')}</p>
                  <ul className="mt-1 list-disc space-y-1 pl-5">
                    {result.warnings.map((warning, index) => (
                      <li key={index}>{warning}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <DialogFooter>
              <Button onClick={onClose}>{t('common.close')}</Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>{t('backup.restoreTitle')}</DialogTitle>
              <DialogDescription className="break-all">
                {t('backup.restoreSource', { name: sourceName })}
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-3 text-sm">
              <p className="rounded-md border border-destructive/50 bg-destructive-tint p-3 font-medium text-destructive">
                {t('backup.restoreWarning')}
              </p>
              <p>{t('backup.restoreSafety')}</p>
              <p className="text-muted-foreground">{t('backup.credentialsNote')}</p>
              <div className="flex items-start gap-2">
                <Checkbox
                  id={checkboxId}
                  checked={acknowledged}
                  onCheckedChange={(checked) => setAcknowledged(checked === true)}
                  disabled={restore.isPending}
                  className="mt-0.5"
                />
                <Label htmlFor={checkboxId} className="font-normal leading-snug">
                  {t('backup.restoreConfirmCheckbox')}
                </Label>
              </div>
              {needsPassword && (
                <div className="space-y-2">
                  <Label htmlFor={`${checkboxId}-password`}>{t('loginSettings.currentPassword')}</Label>
                  <Input
                    id={`${checkboxId}-password`}
                    name="restore-current-password"
                    type="password"
                    autoComplete="current-password"
                    value={currentPassword}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                    disabled={restore.isPending}
                  />
                </div>
              )}
              {error && (
                <p className="text-destructive" role="alert">{error}</p>
              )}
            </div>
            <DialogFooter className="gap-2 sm:gap-0">
              <Button variant="outline" onClick={onClose} disabled={restore.isPending}>
                {t('common.cancel')}
              </Button>
              <Button
                variant="destructive"
                onClick={handleRestore}
                disabled={!acknowledged || (needsPassword && !currentPassword) || restore.isPending}
              >
                {restore.isPending ? (
                  <>
                    <Loader2 className="h-4 w-4 mr-2 animate-spin" aria-hidden />
                    {t('backup.restoring')}
                  </>
                ) : (
                  t('backup.restoreConfirm')
                )}
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
