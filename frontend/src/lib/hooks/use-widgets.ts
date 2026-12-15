import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { widgetsApi, WidgetCreateInput, WidgetUpdateInput } from '@/lib/api/widgets'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'

export const WIDGET_QUERY_KEYS = {
  widgets: ['widgets'] as const,
}

// The server's own message, when it sent one (an origin it refused says
// which); network errors give ''.
export const serverDetail = (error: unknown): string => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : ''
}

/** A destructive toast with the server's message, or a translated fallback. */
export function useErrorToast() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return (error: unknown, fallbackKey: string) =>
    toast({
      title: t('common.error'),
      description: serverDetail(error) || t(fallbackKey),
      variant: 'destructive',
    })
}

export function useWidgets() {
  return useQuery({ queryKey: WIDGET_QUERY_KEYS.widgets, queryFn: widgetsApi.list })
}

/** Creates a widget; the result carries the key, which is shown only once. */
export function useCreateWidget() {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (payload: WidgetCreateInput) => widgetsApi.create(payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: WIDGET_QUERY_KEYS.widgets }),
    onError: (error) => showError(error, 'clients.widgets.createFailed'),
  })
}

export function useUpdateWidget() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: WidgetUpdateInput }) =>
      widgetsApi.update(id, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: WIDGET_QUERY_KEYS.widgets })
      toast({ title: t('common.success'), description: t('clients.widgets.saved') })
    },
    onError: (error) => showError(error, 'clients.widgets.saveFailed'),
  })
}

/** Issues a new key; the result carries it, shown only once. */
export function useRotateWidgetKey() {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => widgetsApi.rotate(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: WIDGET_QUERY_KEYS.widgets }),
    onError: (error) => showError(error, 'clients.widgets.rotateFailed'),
  })
}

export function useRevokeWidget() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => widgetsApi.revoke(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: WIDGET_QUERY_KEYS.widgets })
      toast({ title: t('common.success'), description: t('clients.widgets.revoked') })
    },
    onError: (error) => showError(error, 'clients.widgets.revokeFailed'),
  })
}
