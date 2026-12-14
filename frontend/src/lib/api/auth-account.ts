import apiClient from './client'
import type { ApiResponse } from './schema'

export type LoginAccount = ApiResponse<'LoginAccountResponse'>

export const authAccountApi = {
  /** Where the login comes from and its username. Never the password. */
  get: async () => {
    const response = await apiClient.get<LoginAccount>('/auth/account', {
      headers: { 'Cache-Control': 'no-store' },
    })
    return response.data
  },
}
