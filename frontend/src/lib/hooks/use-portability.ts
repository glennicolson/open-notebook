import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { portabilityApi } from '@/lib/api/portability'
import { mergeApi } from '@/lib/api/organization'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { safeFilename, saveBlob } from '@/lib/utils/download'
import { MergeNotebookRequest } from '@/lib/types/organization'

/** Downloads the notebook as a zip bundle. */
export function useExportNotebook() {
  const { t } = useTranslation()

  return useMutation({
    mutationFn: async ({ id, name }: { id: string; name: string }) => {
      const { blob, filename } = await portabilityApi.exportNotebook(id)
      saveBlob(blob, filename ?? `${safeFilename(name, 'notebook')}.zip`)
    },
    onSuccess: () => {
      toast.success(t('portability.exportSuccess'))
    },
    onError: () => {
      // The error body of a blob request is a blob, not a readable reason.
      toast.error(t('portability.exportFailed'))
    },
  })
}

/**
 * Imports a bundle or a zip of files as a new notebook. Errors are left to the
 * dialog, which shows the server's reason next to the file picker.
 */
export function useImportNotebook() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ file, name }: { file: File; name?: string }) =>
      portabilityApi.importNotebook(file, name),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notebooks })
      queryClient.invalidateQueries({ queryKey: ['sources'] })
      queryClient.invalidateQueries({ queryKey: ['notes'] })
      queryClient.invalidateQueries({ queryKey: ['tags'] })
    },
  })
}

/** Moves another notebook's sources, notes and chats into the target. */
export function useMergeNotebook() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: ({ targetId, data }: { targetId: string; data: MergeNotebookRequest }) =>
      mergeApi.mergeInto(targetId, data),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notebooks })
      queryClient.invalidateQueries({ queryKey: ['sources'] })
      queryClient.invalidateQueries({ queryKey: ['notes'] })
      queryClient.invalidateQueries({ queryKey: ['notebook-chat'] })
      queryClient.invalidateQueries({ queryKey: ['collections'] })
      queryClient.invalidateQueries({ queryKey: ['tags'] })
      toast.success(t('organization.mergeSuccess'), {
        description: t('organization.mergeSuccessDetail', {
          sources: result.sources_moved,
          duplicates: result.sources_already_present,
          notes: result.notes_moved,
          chats: result.chat_sessions_moved,
        }),
      })
    },
    onError: (error: unknown) => {
      toast.error(getApiErrorMessage(error, (key) => t(key), 'organization.mergeFailed'))
    },
  })
}
