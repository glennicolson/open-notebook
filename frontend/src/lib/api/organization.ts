import apiClient from './client'
import {
  Collection,
  CreateCollectionInput,
  UpdateCollectionInput,
  MergeNotebookRequest,
  MergeNotebookResponse,
  Tag,
  TagAssignments,
  TaggableType,
} from '@/lib/types/organization'

export const tagsApi = {
  list: async () => {
    const response = await apiClient.get<Tag[]>('/tags')
    return response.data
  },

  create: async (data: { name: string; color?: string }) => {
    const response = await apiClient.post<Tag>('/tags', data)
    return response.data
  },

  update: async (id: string, data: { name?: string; color?: string }) => {
    const response = await apiClient.put<Tag>(`/tags/${encodeURIComponent(id)}`, data)
    return response.data
  },

  delete: async (id: string) => {
    await apiClient.delete(`/tags/${encodeURIComponent(id)}`)
  },

  /** Tag names per item, for one kind of item or (no `type`) all of them. */
  assignments: async (type?: TaggableType) => {
    const response = await apiClient.get<TagAssignments>('/tags/assignments', {
      params: type ? { type } : undefined,
    })
    return response.data
  },

  forItem: async (itemId: string) => {
    const response = await apiClient.get<Tag[]>(`/tags/items/${encodeURIComponent(itemId)}`)
    return response.data
  },

  /** Replaces the item's tags; unknown names are created by the server. */
  setForItem: async (itemId: string, tags: string[]) => {
    const response = await apiClient.put<Tag[]>(`/tags/items/${encodeURIComponent(itemId)}`, { tags })
    return response.data
  },
}

export const collectionsApi = {
  list: async () => {
    const response = await apiClient.get<Collection[]>('/collections')
    return response.data
  },

  create: async (data: CreateCollectionInput) => {
    const response = await apiClient.post<Collection>('/collections', data)
    return response.data
  },

  update: async (id: string, data: UpdateCollectionInput) => {
    const response = await apiClient.put<Collection>(`/collections/${encodeURIComponent(id)}`, data)
    return response.data
  },

  delete: async (id: string) => {
    await apiClient.delete(`/collections/${encodeURIComponent(id)}`)
  },
}

export const mergeApi = {
  /** Moves the other notebook's sources, notes and chats into `targetId`. */
  mergeInto: async (targetId: string, data: MergeNotebookRequest) => {
    const response = await apiClient.post<MergeNotebookResponse>(
      `/notebooks/${encodeURIComponent(targetId)}/merge`,
      data
    )
    return response.data
  },
}
