import apiClient from './client'
import type { ApiRequest, ApiResponse } from './schema'

export type Role = 'admin' | 'editor' | 'viewer'
export type Scope = 'read' | 'write' | 'admin'

export type SessionEntry = ApiResponse<'SessionEntry'>
export type AccessKeyInfo = ApiResponse<'AccessKeyInfo'>
export type AccessKeyCreated = ApiResponse<'AccessKeyCreatedResponse'>
export type AccessKeyCreateRequest = ApiRequest<'AccessKeyCreateRequest'>
export type UserInfo = ApiResponse<'UserInfo'>
export type UserCreateRequest = ApiRequest<'UserCreateRequest'>
export type UserUpdateRequest = ApiRequest<'UserUpdateRequest'>
export type SetupCodeResponse = ApiResponse<'SetupCodeResponse'>
export type DirectoryEntry = ApiResponse<'UserDirectoryEntry'>
export type AuditEvent = ApiResponse<'AuditEventEntry'>
export type AuditEventList = ApiResponse<'AuditEventListResponse'>
export type OidcConfig = ApiResponse<'OidcConfigResponse'>
export type OidcConfigRequest = ApiRequest<'OidcConfigRequest'>
export type LoginAccountInfo = ApiResponse<'LoginAccountResponse'>

/** The scopes an access key may carry, by the role of the account that makes it. */
export const SCOPES_FOR_ROLE: Record<Role, Scope[]> = {
  viewer: ['read'],
  editor: ['read', 'write'],
  admin: ['read', 'write', 'admin'],
}

export interface AuditFilters {
  event?: string
  actor?: string
  outcome?: '' | 'success' | 'failure'
  since?: string
  until?: string
  limit?: number
  offset?: number
}

/** Drops the empty filters, so the API sees only what was chosen. */
export function auditParams(filters: AuditFilters): Record<string, string | number> {
  const params: Record<string, string | number> = {}
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== null && value !== '') params[key] = value
  }
  return params
}

/**
 * Accounts, sessions, access keys, audit log and single sign-on.
 *
 * Changes that the API confirms with the current password answer 400 on a
 * wrong one, so they can go through apiClient. The TOTP setup and disable
 * answer 401 and go through the auth store (see `startTotp`).
 */
export const accountsApi = {
  updateProfile: async (body: ApiRequest<'ProfileUpdateRequest'>) => {
    const response = await apiClient.put<LoginAccountInfo>('/auth/profile', body)
    return response.data
  },

  listSessions: async () => {
    const response = await apiClient.get<ApiResponse<'SessionListResponse'>>('/auth/sessions', {
      headers: { 'Cache-Control': 'no-store' },
    })
    return response.data.sessions
  },

  revokeSession: async (id: string) => {
    const response = await apiClient.post<ApiResponse<'RevokeAllSessionsResponse'>>(
      `/auth/sessions/${encodeURIComponent(id)}/revoke`
    )
    return response.data
  },

  listAccessKeys: async (everyone = false) => {
    const response = await apiClient.get<ApiResponse<'AccessKeyListResponse'>>('/access-keys', {
      params: everyone ? { everyone: true } : undefined,
    })
    return response.data.keys
  },

  createAccessKey: async (body: AccessKeyCreateRequest) => {
    const response = await apiClient.post<AccessKeyCreated>('/access-keys', body)
    return response.data
  },

  deleteAccessKey: async (id: string) => {
    const response = await apiClient.delete<AccessKeyInfo>(`/access-keys/${encodeURIComponent(id)}`)
    return response.data
  },

  listUsers: async () => {
    const response = await apiClient.get<ApiResponse<'UserListResponse'>>('/users')
    return response.data.users
  },

  directory: async () => {
    const response = await apiClient.get<ApiResponse<'UserDirectoryResponse'>>('/users/directory')
    return response.data.users
  },

  createUser: async (body: UserCreateRequest) => {
    const response = await apiClient.post<SetupCodeResponse>('/users', body)
    return response.data
  },

  updateUser: async (id: string, body: UserUpdateRequest) => {
    const response = await apiClient.patch<UserInfo>(`/users/${encodeURIComponent(id)}`, body)
    return response.data
  },

  resetUser: async (id: string, currentPassword: string) => {
    const response = await apiClient.post<SetupCodeResponse>(
      `/users/${encodeURIComponent(id)}/setup-code`,
      { current_password: currentPassword }
    )
    return response.data
  },

  signOutUser: async (id: string) => {
    const response = await apiClient.post(`/users/${encodeURIComponent(id)}/sign-out`)
    return response.data
  },

  deleteUser: async (id: string, reassignTo: string, currentPassword: string) => {
    const response = await apiClient.post(`/users/${encodeURIComponent(id)}/delete`, {
      reassign_to: reassignTo,
      current_password: currentPassword,
    })
    return response.data
  },

  audit: async (filters: AuditFilters) => {
    const response = await apiClient.get<AuditEventList>('/audit', { params: auditParams(filters) })
    return response.data
  },

  /** The filtered log as CSV, through apiClient so the session is sent. */
  auditCsv: async (filters: AuditFilters) => {
    const response = await apiClient.get<Blob>('/audit/export.csv', {
      params: auditParams({ ...filters, limit: undefined, offset: undefined }),
      responseType: 'blob',
    })
    return { blob: response.data, disposition: response.headers['content-disposition'] as unknown }
  },

  auditSettings: async () => {
    const response = await apiClient.get<ApiResponse<'AuditSettingsResponse'>>('/audit/settings')
    return response.data
  },

  saveAuditSettings: async (retentionDays: number) => {
    const response = await apiClient.put<ApiResponse<'AuditSettingsResponse'>>('/audit/settings', {
      retention_days: retentionDays,
    })
    return response.data
  },

  oidcConfig: async () => {
    const response = await apiClient.get<OidcConfig>('/auth/oidc/config')
    return response.data
  },

  saveOidcConfig: async (body: OidcConfigRequest) => {
    const response = await apiClient.put<OidcConfig>('/auth/oidc/config', body)
    return response.data
  },

  deleteOidcConfig: async () => {
    const response = await apiClient.delete<OidcConfig>('/auth/oidc/config')
    return response.data
  },

  /** Where the browser goes to sign in with the provider. */
  startOidc: async (redirectUri: string) => {
    const response = await apiClient.post<ApiResponse<'OidcStartResponse'>>('/auth/oidc/start', null, {
      params: { redirect_uri: redirectUri },
    })
    return response.data.authorization_url
  },
}
