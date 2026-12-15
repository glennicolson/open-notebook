import apiClient from './client'
import type { ApiResponse } from './schema'
import type { SharedView } from '@/lib/types/shared'

export type NotebookShares = ApiResponse<'NotebookSharesResponse'>
export type NotebookShareEntry = ApiResponse<'NotebookShareEntry'>
export type ShareLinkInfo = ApiResponse<'ShareLinkInfo'>
export type ShareLinkCreated = ApiResponse<'ShareLinkCreatedResponse'>
export type ShareRole = 'editor' | 'viewer'
export type ShareLinkKind = 'notebook' | 'artifact' | 'chat'

export interface ShareLinkInput {
  kind: ShareLinkKind
  target_id?: string | null
  label?: string | null
  expires_in_days?: number | null
}

const nb = (id: string) => `/notebooks/${encodeURIComponent(id)}`

/** Who a notebook is shared with, and its read-only links (ADR-029). */
export const sharingApi = {
  shares: async (notebookId: string) => {
    const response = await apiClient.get<NotebookShares>(`${nb(notebookId)}/shares`)
    return response.data
  },

  share: async (notebookId: string, userId: string, role: ShareRole) => {
    const response = await apiClient.put<NotebookShares>(`${nb(notebookId)}/shares`, {
      user_id: userId,
      role,
    })
    return response.data
  },

  unshare: async (notebookId: string, userId: string) => {
    const response = await apiClient.delete<NotebookShares>(
      `${nb(notebookId)}/shares/${encodeURIComponent(userId)}`
    )
    return response.data
  },

  transfer: async (notebookId: string, userId: string) => {
    const response = await apiClient.put<NotebookShares>(`${nb(notebookId)}/owner`, { user_id: userId })
    return response.data
  },

  links: async (notebookId: string) => {
    const response = await apiClient.get<ApiResponse<'ShareLinkListResponse'>>(`${nb(notebookId)}/share-links`)
    return response.data.links
  },

  createLink: async (notebookId: string, input: ShareLinkInput) => {
    const response = await apiClient.post<ShareLinkCreated>(`${nb(notebookId)}/share-links`, input)
    return response.data
  },

  revokeLink: async (linkId: string) => {
    const response = await apiClient.delete<ShareLinkInfo>(`/share-links/${encodeURIComponent(linkId)}`)
    return response.data
  },

  /** The public view behind a link. Needs no session: the token is the permission. */
  shared: async (token: string) => {
    const response = await apiClient.get<SharedView>(`/shared/${encodeURIComponent(token)}`, {
      headers: { 'Cache-Control': 'no-store' },
    })
    return response.data
  },
}
