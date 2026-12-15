import apiClient from './client'

/** What a comment is about. Chat answers are `<chat session id>#<message id>`. */
export type CommentTargetKind = 'note' | 'source' | 'artifact' | 'chat_message'

export interface CommentTarget {
  kind: CommentTargetKind
  id: string
}

/** The quoted passage of a source a comment is about. */
export interface CommentAnchor {
  quote: string
  prefix?: string
  suffix?: string
  start?: number | null
  end?: number | null
}

export interface CommentPerson {
  id: string
  username: string
  display_name: string
}

export interface CommentItem {
  id: string
  notebook_id: string
  target_kind: CommentTargetKind
  target_id: string
  anchor?: CommentAnchor | null
  parent_id?: string | null
  body: string
  mentions: CommentPerson[]
  author_id?: string | null
  author_name: string
  is_mine: boolean
  resolved: boolean
  resolved_by?: string | null
  resolved_at?: string | null
  edited_at?: string | null
  created?: string | null
  updated?: string | null
  can_edit: boolean
  can_delete: boolean
}

export interface CommentThread extends CommentItem {
  replies: CommentItem[]
}

export interface CommentThreadList {
  threads: CommentThread[]
  can_comment: boolean
}

export interface CommentCount {
  target_kind: CommentTargetKind
  target_id: string
  open: number
  total: number
}

export interface NewComment {
  target_kind: CommentTargetKind
  target_id: string
  body: string
  anchor?: CommentAnchor | null
  mentions?: string[]
}

export interface NotificationItem {
  id: string
  kind: 'mention' | 'reply'
  comment_id?: string | null
  thread_id?: string | null
  notebook_id?: string | null
  notebook_name: string
  target_kind?: CommentTargetKind | null
  target_id?: string | null
  actor_name: string
  excerpt: string
  read: boolean
  created?: string | null
}

export interface NotificationList {
  notifications: NotificationItem[]
  unread: number
}

const nb = (id: string) => `/notebooks/${encodeURIComponent(id)}`
const cm = (id: string) => `/comments/${encodeURIComponent(id)}`

export const commentsApi = {
  threads: async (notebookId: string, target?: CommentTarget) => {
    const response = await apiClient.get<CommentThreadList>(`${nb(notebookId)}/comments`, {
      params: target ? { target_kind: target.kind, target_id: target.id } : undefined,
    })
    return response.data
  },

  counts: async (notebookId: string) => {
    const response = await apiClient.get<{ counts: CommentCount[] }>(
      `${nb(notebookId)}/comments/counts`
    )
    return response.data.counts
  },

  mentionable: async (notebookId: string, q?: string) => {
    const response = await apiClient.get<{ people: CommentPerson[] }>(
      `${nb(notebookId)}/mentionable`,
      { params: q ? { q } : undefined }
    )
    return response.data.people
  },

  create: async (notebookId: string, comment: NewComment) => {
    const response = await apiClient.post<CommentThread>(`${nb(notebookId)}/comments`, comment)
    return response.data
  },

  reply: async (commentId: string, body: string, mentions: string[]) => {
    const response = await apiClient.post<CommentItem>(`${cm(commentId)}/replies`, {
      body,
      mentions,
    })
    return response.data
  },

  edit: async (commentId: string, body: string, mentions?: string[]) => {
    const response = await apiClient.patch<CommentItem>(cm(commentId), { body, mentions })
    return response.data
  },

  remove: async (commentId: string) => {
    await apiClient.delete(cm(commentId))
  },

  setResolved: async (commentId: string, resolved: boolean) => {
    const response = await apiClient.post<CommentThread>(
      `${cm(commentId)}/${resolved ? 'resolve' : 'reopen'}`
    )
    return response.data
  },
}

export const notificationsApi = {
  list: async (unreadOnly = false) => {
    const response = await apiClient.get<NotificationList>('/notifications', {
      params: { unread_only: unreadOnly, limit: 30 },
    })
    return response.data
  },

  unread: async () => {
    const response = await apiClient.get<{ unread: number }>('/notifications/unread-count')
    return response.data.unread
  },

  markRead: async (id: string) => {
    await apiClient.post(`/notifications/${encodeURIComponent(id)}/read`)
  },

  markAllRead: async () => {
    await apiClient.post('/notifications/read-all')
  },
}
