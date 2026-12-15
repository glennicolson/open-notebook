import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { galleryApi, foldersApi } from '@/lib/api/gallery'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { COLLECTION_KEYS } from '@/lib/hooks/use-collections'
import { SHARING_KEYS } from '@/lib/hooks/use-sharing'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import type {
  CurateRequest,
  DuplicateRequest,
  GallerySettings,
  PublishRequest,
} from '@/lib/types/gallery'

export const GALLERY_KEYS = {
  all: ['gallery'] as const,
  admin: ['gallery', 'admin'] as const,
  status: (notebookId: string) => ['gallery', 'status', notebookId] as const,
  public: ['gallery', 'public'] as const,
  folderPath: (folderId: string) => ['collections', 'path', folderId] as const,
}

function useErrorToast(fallback: string) {
  const { t } = useTranslation()
  return (error: unknown) => toast.error(getApiErrorMessage(error, (key) => t(key), fallback))
}

export function useGallery() {
  return useQuery({ queryKey: GALLERY_KEYS.all, queryFn: () => galleryApi.gallery() })
}

export function useNotebookGalleryStatus(notebookId: string) {
  return useQuery({
    queryKey: GALLERY_KEYS.status(notebookId),
    queryFn: () => galleryApi.status(notebookId),
    enabled: !!notebookId,
  })
}

export function usePublicGallery() {
  return useQuery({
    queryKey: GALLERY_KEYS.public,
    queryFn: () => galleryApi.publicGallery(),
    retry: false,
  })
}

export function useAdminGallery(enabled: boolean) {
  return useQuery({
    queryKey: GALLERY_KEYS.admin,
    queryFn: () => galleryApi.admin(),
    enabled,
  })
}

export function useSetFeatured(notebookId: string) {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast('collab.gallery.saveFailed')
  return useMutation({
    mutationFn: (featured: boolean) => galleryApi.setFeatured(notebookId, featured),
    onSuccess: (status) => {
      queryClient.invalidateQueries({ queryKey: GALLERY_KEYS.all })
      toast.success(t(status.featured ? 'collab.gallery.featuredOn' : 'collab.gallery.featuredOff'))
    },
    onError,
  })
}

export function usePublishToGallery(notebookId: string) {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast('collab.gallery.saveFailed')
  return useMutation({
    mutationFn: (data: PublishRequest) => galleryApi.publish(notebookId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: GALLERY_KEYS.all })
      queryClient.invalidateQueries({ queryKey: SHARING_KEYS.links(notebookId) })
      toast.success(t('collab.gallery.published'))
    },
    onError,
  })
}

export function useUnpublishFromGallery(notebookId: string) {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast('collab.gallery.saveFailed')
  return useMutation({
    mutationFn: () => galleryApi.unpublish(notebookId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: GALLERY_KEYS.all })
      queryClient.invalidateQueries({ queryKey: SHARING_KEYS.links(notebookId) })
      toast.success(t('collab.gallery.unpublished'))
    },
    onError,
  })
}

export function useDuplicateNotebook() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast('collab.gallery.copyFailed')
  return useMutation({
    mutationFn: ({ notebookId, data }: { notebookId: string; data: DuplicateRequest }) =>
      galleryApi.duplicate(notebookId, data),
    onSuccess: (copy) => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notebooks })
      toast.success(t('collab.gallery.copied', { name: copy.name }))
    },
    onError,
  })
}

export function useUpdateGallerySettings() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast('collab.gallery.saveFailed')
  return useMutation({
    mutationFn: (data: Partial<GallerySettings>) => galleryApi.updateSettings(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: GALLERY_KEYS.all })
      toast.success(t('collab.gallery.settingsSaved'))
    },
    onError,
  })
}

export function useCurateEntry() {
  const queryClient = useQueryClient()
  const onError = useErrorToast('collab.gallery.saveFailed')
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: CurateRequest }) => galleryApi.curate(id, data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: GALLERY_KEYS.all }),
    onError,
  })
}

export function useRemoveGalleryEntry() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast('collab.gallery.saveFailed')
  return useMutation({
    mutationFn: (id: string) => galleryApi.removeEntry(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: GALLERY_KEYS.all })
      toast.success(t('collab.gallery.entryRemoved'))
    },
    onError,
  })
}

// --- folders -----------------------------------------------------------------------

export function useFolderPath(folderId: string | null) {
  return useQuery({
    queryKey: GALLERY_KEYS.folderPath(folderId ?? ''),
    queryFn: () => foldersApi.path(folderId as string),
    enabled: !!folderId,
  })
}

export function useMoveFolder() {
  const queryClient = useQueryClient()
  const onError = useErrorToast('collab.gallery.folderMoveFailed')
  return useMutation({
    mutationFn: ({ id, parentId }: { id: string; parentId: string | null }) =>
      foldersApi.move(id, parentId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: COLLECTION_KEYS.all }),
    onError,
  })
}

export function useMoveNotebookToFolder() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast('collab.gallery.folderMoveFailed')
  return useMutation({
    mutationFn: ({
      folderId,
      notebookId,
      fromFolderId,
    }: {
      folderId: string
      notebookId: string
      fromFolderId?: string | null
    }) => foldersApi.moveNotebook(folderId, notebookId, fromFolderId),
    onSuccess: (folder) => {
      queryClient.invalidateQueries({ queryKey: COLLECTION_KEYS.all })
      toast.success(t('collab.gallery.notebookMoved', { folder: folder.name }))
    },
    onError,
  })
}

export function useCreateFolder() {
  const queryClient = useQueryClient()
  const onError = useErrorToast('organization.collectionSaveFailed')
  return useMutation({
    mutationFn: ({ name, parentId }: { name: string; parentId: string | null }) =>
      foldersApi.create(name, parentId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: COLLECTION_KEYS.all }),
    onError,
  })
}
