import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { collectionsApi } from '@/lib/api/organization'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { CreateCollectionInput, UpdateCollectionInput } from '@/lib/types/organization'

export const COLLECTION_KEYS = {
  all: ['collections'] as const,
}

export function useCollections() {
  return useQuery({
    queryKey: COLLECTION_KEYS.all,
    queryFn: () => collectionsApi.list(),
  })
}

export function useCreateCollection() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: (data: CreateCollectionInput) => collectionsApi.create(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: COLLECTION_KEYS.all })
      toast.success(t('organization.collectionCreated'))
    },
    onError: (error: unknown) => {
      // A duplicate name is a 409 whose detail says so.
      toast.error(getApiErrorMessage(error, (key) => t(key), 'organization.collectionSaveFailed'))
    },
  })
}

export function useUpdateCollection() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: UpdateCollectionInput }) =>
      collectionsApi.update(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: COLLECTION_KEYS.all })
      toast.success(t('organization.collectionUpdated'))
    },
    onError: (error: unknown) => {
      toast.error(getApiErrorMessage(error, (key) => t(key), 'organization.collectionSaveFailed'))
    },
  })
}

export function useDeleteCollection() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()

  return useMutation({
    mutationFn: (id: string) => collectionsApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: COLLECTION_KEYS.all })
      toast.success(t('organization.collectionDeleted'))
    },
    onError: (error: unknown) => {
      toast.error(getApiErrorMessage(error, (key) => t(key), 'organization.collectionDeleteFailed'))
    },
  })
}
