import { useQuery } from '@tanstack/react-query'
import { passkeysApi } from '@/lib/api/passkeys'

export const PASSKEYS_KEY = ['auth', 'passkeys'] as const

/** The login's passkeys (Settings > Account > Passkeys). */
export function usePasskeys(enabled = true) {
  return useQuery({
    queryKey: PASSKEYS_KEY,
    queryFn: () => passkeysApi.list(),
    enabled,
    // Another device or the terminal command may have changed them.
    staleTime: 0,
  })
}
