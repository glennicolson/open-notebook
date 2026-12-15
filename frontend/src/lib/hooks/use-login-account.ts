import { useQuery } from '@tanstack/react-query'
import { authAccountApi } from '@/lib/api/auth-account'

export const LOGIN_ACCOUNT_KEY = ['auth', 'account'] as const

/** Where the instance's login comes from and its username (Settings > Account > Login). */
export function useLoginAccount() {
  return useQuery({
    queryKey: LOGIN_ACCOUNT_KEY,
    queryFn: () => authAccountApi.get(),
    // Another device or the terminal command may have changed it.
    staleTime: 0,
  })
}
