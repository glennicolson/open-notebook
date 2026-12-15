import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { sharingApi, ShareLinkInput, ShareRole } from '@/lib/api/sharing'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const SHARING_KEYS = {
  shares: (notebookId: string) => ['sharing', notebookId, 'shares'] as const,
  links: (notebookId: string) => ['sharing', notebookId, 'links'] as const,
}

function useErrorToast() {
  const { t } = useTranslation()
  return (error: unknown) => toast.error(getApiErrorMessage(error, t))
}

export function useNotebookShares(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: SHARING_KEYS.shares(notebookId),
    queryFn: () => sharingApi.shares(notebookId),
    enabled: enabled && !!notebookId,
  })
}

/** Share, change a role, stop sharing or hand over the notebook. */
export function useChangeShares(notebookId: string) {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  const onSuccess = (data: Awaited<ReturnType<typeof sharingApi.shares>>) => {
    queryClient.setQueryData(SHARING_KEYS.shares(notebookId), data)
  }
  return {
    share: useMutation({
      mutationFn: ({ userId, role }: { userId: string; role: ShareRole }) =>
        sharingApi.share(notebookId, userId, role),
      onSuccess,
      onError,
    }),
    unshare: useMutation({
      mutationFn: (userId: string) => sharingApi.unshare(notebookId, userId),
      onSuccess,
      onError,
    }),
    transfer: useMutation({
      mutationFn: (userId: string) => sharingApi.transfer(notebookId, userId),
      onSuccess: (data) => {
        onSuccess(data)
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notebooks })
      },
      onError,
    }),
  }
}

export function useShareLinks(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: SHARING_KEYS.links(notebookId),
    queryFn: () => sharingApi.links(notebookId),
    enabled: enabled && !!notebookId,
  })
}

export function useCreateShareLink(notebookId: string) {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (input: ShareLinkInput) => sharingApi.createLink(notebookId, input),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: SHARING_KEYS.links(notebookId) }),
    onError,
  })
}

export function useRevokeShareLink(notebookId: string) {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (linkId: string) => sharingApi.revokeLink(linkId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: SHARING_KEYS.links(notebookId) })
      toast.success(t('accounts.linkRevoked'))
    },
    onError,
  })
}

export function useSharedView(token: string) {
  return useQuery({
    queryKey: ['shared', token],
    queryFn: () => sharingApi.shared(token),
    enabled: !!token,
    retry: false,
  })
}
