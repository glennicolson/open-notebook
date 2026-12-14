import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { backupApi } from '@/lib/api/backup'
import { insightsApi } from '@/lib/api/insights'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { saveBlob } from '@/lib/utils/download'
import { RestoreSource } from '@/lib/types/backup'

export const BACKUP_KEYS = {
  all: ['backups'] as const,
}

export function useBackups() {
  return useQuery({
    queryKey: BACKUP_KEYS.all,
    queryFn: () => backupApi.list(),
  })
}

/**
 * Queues a backup and waits for the background worker to finish it, so
 * `isPending` covers the whole run and the list is fresh when it resolves.
 */
export function useCreateBackup() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: async (label?: string) => {
      const job = await backupApi.create(label)
      const status = await insightsApi.waitForCommand(job.job_id)
      if (!status || status.status !== 'completed') {
        // The worker's own reason when it gave one; the fallback otherwise.
        throw new Error(status?.error_message || '')
      }
      return status
    },
    onSuccess: () => {
      toast.success(t('backup.createSuccess'))
    },
    onError: (error: unknown) => {
      toast.error(getApiErrorMessage(error, (key) => t(key), 'backup.createFailed'))
    },
    onSettled: () => {
      // Also after a failure: a failed job can still have left an archive.
      queryClient.invalidateQueries({ queryKey: BACKUP_KEYS.all })
    },
  })
}

export function useDeleteBackup() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: (name: string) => backupApi.delete(name),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: BACKUP_KEYS.all })
      toast.success(t('backup.deleteSuccess'))
    },
    onError: (error: unknown) => {
      toast.error(getApiErrorMessage(error, (key) => t(key), 'backup.deleteFailed'))
    },
  })
}

export function useDownloadBackup() {
  const { t } = useTranslation()

  return useMutation({
    mutationFn: async (name: string) => {
      const blob = await backupApi.download(name)
      saveBlob(blob, name)
    },
    onError: () => {
      // The error body of a blob request is a blob, not a readable reason.
      toast.error(t('backup.downloadFailed'))
    },
  })
}

/**
 * Replaces all current data. Every cached query is stale afterwards, so the
 * whole cache is invalidated. Errors are left to the caller: the dialog shows
 * the server's reason (invalid archive, newer schema, …) in place.
 */
export function useRestoreBackup() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({
      source,
      force,
      currentPassword,
    }: {
      source: RestoreSource
      force: boolean
      currentPassword?: string
    }) => backupApi.restore(source, force, currentPassword),
    onSuccess: () => {
      queryClient.invalidateQueries()
    },
  })
}
