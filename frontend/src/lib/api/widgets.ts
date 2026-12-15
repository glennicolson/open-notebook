import apiClient from './client'
import type { ApiRequest, ApiResponse } from './schema'

/** A chat widget as listed: the key itself is never sent again, only its hint. */
export type Widget = ApiResponse<'WidgetResponse'>
/** Returned by create and rotate only: carries the key, shown once. */
export type WidgetWithKey = ApiResponse<'WidgetWithKeyResponse'>
export type WidgetCreateInput = ApiRequest<'WidgetCreate'>
export type WidgetUpdateInput = ApiRequest<'WidgetUpdate'>

const enc = encodeURIComponent

export const widgetsApi = {
  list: async () => (await apiClient.get<Widget[]>('/widgets')).data,
  get: async (widgetId: string) => (await apiClient.get<Widget>(`/widgets/${enc(widgetId)}`)).data,
  create: async (payload: WidgetCreateInput) =>
    (await apiClient.post<WidgetWithKey>('/widgets', payload)).data,
  update: async (widgetId: string, payload: WidgetUpdateInput) =>
    (await apiClient.patch<Widget>(`/widgets/${enc(widgetId)}`, payload)).data,
  /** Issues a new key; the old one stops working at once. */
  rotate: async (widgetId: string) =>
    (await apiClient.post<WidgetWithKey>(`/widgets/${enc(widgetId)}/rotate`)).data,
  revoke: async (widgetId: string) => {
    await apiClient.delete(`/widgets/${enc(widgetId)}`)
  },
}

/** One origin per line; blank lines and trailing slashes dropped, duplicates removed. */
export function parseOrigins(text: string): string[] {
  const origins = text
    .split(/[\n,]/)
    .map((line) => line.trim().replace(/\/+$/, ''))
    .filter(Boolean)
  return Array.from(new Set(origins))
}

export default widgetsApi
