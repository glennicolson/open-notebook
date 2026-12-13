import { ReactNode } from 'react'
import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { credentialsApi } from '@/lib/api/credentials'
import { useCreateCredential, useUpdateCredential } from './use-credentials'

vi.mock('@/lib/api/credentials', () => ({
  credentialsApi: {
    create: vi.fn(),
    update: vi.fn(),
  },
}))

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

// What the API answers (422) while OPEN_NOTEBOOK_ENCRYPTION_KEY is the public
// example value: PLACEHOLDER_KEY_MESSAGE in open_notebook/utils/encryption.py.
const PLACEHOLDER_REFUSAL = {
  response: {
    status: 422,
    data: {
      detail:
        'OPEN_NOTEBOOK_ENCRYPTION_KEY is still the public example value ' +
        '(change-me-to-a-secret-string), so a credential saved now could be decrypted by anyone.',
    },
  },
}

function wrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
}

describe('credential mutations', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('explains a save refused under the public example encryption key', async () => {
    vi.mocked(credentialsApi.create).mockRejectedValue(PLACEHOLDER_REFUSAL)
    const { result } = renderHook(() => useCreateCredential(), { wrapper })

    act(() => {
      result.current.mutate({ name: 'Work', provider: 'openai', modalities: ['language'] })
    })

    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(toast.error).toHaveBeenCalledWith('common.error', {
      description: 'credentialSafety.placeholderKeyRefused',
    })
  })

  it('explains the same refusal on update', async () => {
    vi.mocked(credentialsApi.update).mockRejectedValue(PLACEHOLDER_REFUSAL)
    const { result } = renderHook(() => useUpdateCredential(), { wrapper })

    act(() => {
      result.current.mutate({ credentialId: 'credential:abc', data: { name: 'Renamed' } })
    })

    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(toast.error).toHaveBeenCalledWith('common.error', {
      description: 'credentialSafety.placeholderKeyRefused',
    })
  })

  it("shows the API's own message for other save errors", async () => {
    vi.mocked(credentialsApi.create).mockRejectedValue({
      response: { status: 400, data: { detail: 'Invalid URL: private address not allowed' } },
    })
    const { result } = renderHook(() => useCreateCredential(), { wrapper })

    act(() => {
      result.current.mutate({ name: 'Work', provider: 'openai', modalities: ['language'] })
    })

    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(toast.error).toHaveBeenCalledWith('common.error', {
      description: 'Invalid URL: private address not allowed',
    })
  })

  it('falls back to a generic error when the API gives no detail', async () => {
    vi.mocked(credentialsApi.create).mockRejectedValue({ response: { status: 500, data: {} } })
    const { result } = renderHook(() => useCreateCredential(), { wrapper })

    act(() => {
      result.current.mutate({ name: 'Work', provider: 'openai', modalities: ['language'] })
    })

    await waitFor(() => expect(toast.error).toHaveBeenCalled())
    expect(toast.error).toHaveBeenCalledWith('common.error', {
      description: 'An unexpected error occurred',
    })
  })
})
