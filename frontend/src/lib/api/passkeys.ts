import apiClient from './client'
import type { ApiResponse } from './schema'

export type PasskeyList = ApiResponse<'PasskeyListResponse'>
export type PasskeyInfo = ApiResponse<'PasskeyInfo'>

export const passkeysApi = {
  /**
   * The login's passkeys and the number of recovery codes left. Changes carry
   * the current password and go through the auth store (see `addPasskey`).
   */
  list: async () => {
    const response = await apiClient.get<PasskeyList>('/auth/passkeys', {
      headers: { 'Cache-Control': 'no-store' },
    })
    return response.data
  },
}
