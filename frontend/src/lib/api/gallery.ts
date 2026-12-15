import apiClient from './client'
import type {
  AdminGalleryResponse,
  CurateRequest,
  DuplicateRequest,
  DuplicateResponse,
  Folder,
  FolderPathEntry,
  GalleryEntry,
  GalleryResponse,
  GallerySettings,
  NotebookGalleryStatus,
  PublicGalleryResponse,
  PublishRequest,
} from '@/lib/types/gallery'

const nb = (id: string) => `/notebooks/${encodeURIComponent(id)}`

/** Featured notebooks, the gallery and copies (ADR-044). */
export const galleryApi = {
  gallery: async () => (await apiClient.get<GalleryResponse>('/gallery')).data,

  status: async (notebookId: string) =>
    (await apiClient.get<NotebookGalleryStatus>(`${nb(notebookId)}/gallery`)).data,

  setFeatured: async (notebookId: string, featured: boolean) =>
    (await apiClient.put<NotebookGalleryStatus>(`${nb(notebookId)}/featured`, { featured })).data,

  publish: async (notebookId: string, data: PublishRequest) =>
    (await apiClient.post<NotebookGalleryStatus>(`${nb(notebookId)}/gallery`, data)).data,

  unpublish: async (notebookId: string) =>
    (await apiClient.delete<NotebookGalleryStatus>(`${nb(notebookId)}/gallery`)).data,

  duplicate: async (notebookId: string, data: DuplicateRequest) =>
    (await apiClient.post<DuplicateResponse>(`${nb(notebookId)}/duplicate`, data)).data,

  admin: async () => (await apiClient.get<AdminGalleryResponse>('/admin/gallery')).data,

  updateSettings: async (data: Partial<GallerySettings>) =>
    (await apiClient.put<GallerySettings>('/admin/gallery/settings', data)).data,

  curate: async (entryId: string, data: CurateRequest) =>
    (
      await apiClient.patch<GalleryEntry>(
        `/admin/gallery/entries/${encodeURIComponent(entryId)}`,
        data
      )
    ).data,

  removeEntry: async (entryId: string) =>
    (
      await apiClient.delete<AdminGalleryResponse>(
        `/admin/gallery/entries/${encodeURIComponent(entryId)}`
      )
    ).data,

  /** The public page: needs no login, 404 while an admin has it off. */
  publicGallery: async () =>
    (await apiClient.get<PublicGalleryResponse>('/gallery/public')).data,
}

const folder = (id: string) => `/collections/${encodeURIComponent(id)}`

/** Nested folders (collections with a parent). */
export const foldersApi = {
  move: async (folderId: string, parentId: string | null, position?: number) =>
    (
      await apiClient.post<Folder>(`${folder(folderId)}/move`, {
        parent_id: parentId,
        ...(position === undefined ? {} : { position }),
      })
    ).data,

  path: async (folderId: string) =>
    (await apiClient.get<FolderPathEntry[]>(`${folder(folderId)}/path`)).data,

  moveNotebook: async (folderId: string, notebookId: string, fromFolderId?: string | null) =>
    (
      await apiClient.post<Folder>(`${folder(folderId)}/notebooks`, {
        notebook_id: notebookId,
        from_collection_id: fromFolderId ?? null,
      })
    ).data,

  removeNotebook: async (folderId: string, notebookId: string) => {
    await apiClient.delete(`${folder(folderId)}/notebooks/${encodeURIComponent(notebookId)}`)
  },

  create: async (name: string, parentId: string | null) =>
    (await apiClient.post<Folder>('/collections', { name, parent_id: parentId })).data,
}
