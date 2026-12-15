import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  commentsApi,
  notificationsApi,
  type CommentTarget,
  type NewComment,
} from '@/lib/api/comments'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const COMMENT_KEYS = {
  all: ['comments'] as const,
  notebook: (notebookId: string) => ['comments', notebookId] as const,
  threads: (notebookId: string, target?: CommentTarget) =>
    ['comments', notebookId, 'threads', target?.kind ?? 'all', target?.id ?? 'all'] as const,
  counts: (notebookId: string) => ['comments', notebookId, 'counts'] as const,
  mentionable: (notebookId: string, q: string) =>
    ['comments', notebookId, 'mentionable', q] as const,
  notifications: ['notifications'] as const,
  unread: ['notifications', 'unread'] as const,
}

/** How often the bell asks for new notifications. */
export const NOTIFICATION_POLL_MS = 30_000

export function useCommentThreads(notebookId: string, target?: CommentTarget, enabled = true) {
  return useQuery({
    queryKey: COMMENT_KEYS.threads(notebookId, target),
    queryFn: () => commentsApi.threads(notebookId, target),
    enabled: enabled && !!notebookId,
    staleTime: 15_000,
  })
}

export function useCommentCounts(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: COMMENT_KEYS.counts(notebookId),
    queryFn: () => commentsApi.counts(notebookId),
    enabled: enabled && !!notebookId,
    staleTime: 30_000,
  })
}

export function useMentionable(notebookId: string, q: string, enabled = true) {
  return useQuery({
    queryKey: COMMENT_KEYS.mentionable(notebookId, q),
    queryFn: () => commentsApi.mentionable(notebookId, q),
    enabled: enabled && !!notebookId,
    staleTime: 60_000,
  })
}

/** Start, reply, edit, delete, resolve and reopen comments in a notebook. */
export function useCommentActions(notebookId: string) {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = (error: unknown) => toast.error(getApiErrorMessage(error, t))
  const onSuccess = () => {
    queryClient.invalidateQueries({ queryKey: COMMENT_KEYS.notebook(notebookId) })
  }
  return {
    create: useMutation({
      mutationFn: (comment: NewComment) => commentsApi.create(notebookId, comment),
      onSuccess,
      onError,
    }),
    reply: useMutation({
      mutationFn: ({ id, body, mentions }: { id: string; body: string; mentions: string[] }) =>
        commentsApi.reply(id, body, mentions),
      onSuccess,
      onError,
    }),
    edit: useMutation({
      mutationFn: ({ id, body, mentions }: { id: string; body: string; mentions?: string[] }) =>
        commentsApi.edit(id, body, mentions),
      onSuccess,
      onError,
    }),
    remove: useMutation({
      mutationFn: (id: string) => commentsApi.remove(id),
      onSuccess,
      onError,
    }),
    setResolved: useMutation({
      mutationFn: ({ id, resolved }: { id: string; resolved: boolean }) =>
        commentsApi.setResolved(id, resolved),
      onSuccess,
      onError,
    }),
  }
}

export function useUnreadNotifications(enabled = true) {
  return useQuery({
    queryKey: COMMENT_KEYS.unread,
    queryFn: () => notificationsApi.unread(),
    enabled,
    refetchInterval: NOTIFICATION_POLL_MS,
    refetchIntervalInBackground: false,
    staleTime: 10_000,
  })
}

export function useNotifications(enabled = true) {
  return useQuery({
    queryKey: COMMENT_KEYS.notifications,
    queryFn: () => notificationsApi.list(false),
    enabled,
    staleTime: 5_000,
  })
}

export function useNotificationActions() {
  const queryClient = useQueryClient()
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: COMMENT_KEYS.notifications })
  return {
    markRead: useMutation({ mutationFn: notificationsApi.markRead, onSuccess: refresh }),
    markAllRead: useMutation({ mutationFn: notificationsApi.markAllRead, onSuccess: refresh }),
  }
}
