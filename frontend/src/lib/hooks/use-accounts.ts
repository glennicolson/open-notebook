import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import {
  accountsApi,
  AccessKeyCreateRequest,
  AuditFilters,
  OidcConfigRequest,
  Role,
  UserCreateRequest,
  UserUpdateRequest,
} from '@/lib/api/accounts'
import { LOGIN_ACCOUNT_KEY, useLoginAccount } from '@/lib/hooks/use-login-account'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const ACCOUNT_KEYS = {
  sessions: ['auth', 'sessions'] as const,
  accessKeys: (everyone: boolean) => ['access-keys', { everyone }] as const,
  users: ['users'] as const,
  directory: ['users', 'directory'] as const,
  audit: (filters: AuditFilters) => ['audit', filters] as const,
  auditSettings: ['audit', 'settings'] as const,
  oidc: ['auth', 'oidc'] as const,
}

/**
 * Who is signed in, as far as the screens care: accounts in the database
 * (multi-user), the role, and whether that role may change things. Before
 * the account is known, or with the single login of the configuration,
 * everything is allowed (the API still decides).
 */
export function useAccountRole() {
  const { data } = useLoginAccount()
  const multiUser = data?.source === 'database'
  const role = (multiUser ? data?.role : null) as Role | null
  return {
    account: data,
    multiUser,
    role,
    isAdmin: multiUser && role === 'admin',
    // May manage instance-wide things (connectors, webhooks, MCP servers, the
    // Telegram bot): an admin account, or the configured login / no login.
    canManageInstance: !multiUser || role === 'admin',
    canWrite: !multiUser || role !== 'viewer',
  }
}

function useErrorToast() {
  const { t } = useTranslation()
  return (error: unknown) => toast.error(getApiErrorMessage(error, t))
}

export function useProfileUpdate() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: accountsApi.updateProfile,
    onSuccess: (data) => {
      queryClient.setQueryData(LOGIN_ACCOUNT_KEY, data)
      toast.success(t('accounts.profileSaved'))
    },
    onError,
  })
}

export function useSessions(enabled = true) {
  return useQuery({
    queryKey: ACCOUNT_KEYS.sessions,
    queryFn: accountsApi.listSessions,
    enabled,
    staleTime: 0,
  })
}

export function useRevokeSession() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: accountsApi.revokeSession,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ACCOUNT_KEYS.sessions }),
    onError,
  })
}

export function useAccessKeys(everyone: boolean, enabled = true) {
  return useQuery({
    queryKey: ACCOUNT_KEYS.accessKeys(everyone),
    queryFn: () => accountsApi.listAccessKeys(everyone),
    enabled,
  })
}

/** Errors stay with the dialog (it shows them next to the password field). */
export function useCreateAccessKey() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: AccessKeyCreateRequest) => accountsApi.createAccessKey(body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['access-keys'] }),
  })
}

export function useDeleteAccessKey() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: accountsApi.deleteAccessKey,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['access-keys'] })
      toast.success(t('accounts.keyRevoked'))
    },
    onError,
  })
}

export function useUsers(enabled = true) {
  return useQuery({ queryKey: ACCOUNT_KEYS.users, queryFn: accountsApi.listUsers, enabled })
}

export function useUserDirectory(enabled = true) {
  return useQuery({ queryKey: ACCOUNT_KEYS.directory, queryFn: accountsApi.directory, enabled })
}

/** Errors stay with the dialog that asked (it may need the password again). */
export function useCreateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: UserCreateRequest) => accountsApi.createUser(body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ACCOUNT_KEYS.users }),
  })
}

export function useUpdateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: UserUpdateRequest }) => accountsApi.updateUser(id, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ACCOUNT_KEYS.users }),
  })
}

export function useResetUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, password }: { id: string; password: string }) => accountsApi.resetUser(id, password),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ACCOUNT_KEYS.users }),
  })
}

export function useSignOutUser() {
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: accountsApi.signOutUser,
    onSuccess: () => toast.success(t('accounts.userSignedOut')),
    onError,
  })
}

export function useDeleteUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, reassignTo, password }: { id: string; reassignTo: string; password: string }) =>
      accountsApi.deleteUser(id, reassignTo, password),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ACCOUNT_KEYS.users }),
  })
}

export function useAuditEvents(filters: AuditFilters, enabled = true) {
  return useQuery({
    queryKey: ACCOUNT_KEYS.audit(filters),
    queryFn: () => accountsApi.audit(filters),
    enabled,
    staleTime: 0,
  })
}

export function useAuditSettings(enabled = true) {
  return useQuery({ queryKey: ACCOUNT_KEYS.auditSettings, queryFn: accountsApi.auditSettings, enabled })
}

export function useSaveAuditSettings() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: accountsApi.saveAuditSettings,
    onSuccess: (data) => {
      queryClient.setQueryData(ACCOUNT_KEYS.auditSettings, data)
      toast.success(t('accounts.retentionSaved'))
    },
    onError,
  })
}

export function useOidcConfig(enabled = true) {
  return useQuery({ queryKey: ACCOUNT_KEYS.oidc, queryFn: accountsApi.oidcConfig, enabled })
}

/** Errors stay with the form (it shows them next to the password field). */
export function useSaveOidcConfig() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: OidcConfigRequest) => accountsApi.saveOidcConfig(body),
    onSuccess: (data) => queryClient.setQueryData(ACCOUNT_KEYS.oidc, data),
  })
}

export function useDeleteOidcConfig() {
  const queryClient = useQueryClient()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: accountsApi.deleteOidcConfig,
    onSuccess: (data) => {
      queryClient.setQueryData(ACCOUNT_KEYS.oidc, data)
      toast.success(t('accounts.ssoRemoved'))
    },
    onError,
  })
}
