import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'

import ConnectorOAuthPage from './page'
import { connectorsApi } from '@/lib/api/sources-batch'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const nav = vi.hoisted(() => ({ query: '' }))

vi.mock('next/navigation', () => ({
  useSearchParams: () => new URLSearchParams(nav.query),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => '/settings/connectors/oauth',
}))

vi.mock('@/components/layout/AppShell', () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

vi.mock('@/lib/api/sources-batch', () => ({
  connectorsApi: { completeOAuth: vi.fn() },
}))

const completeOAuth = vi.mocked(connectorsApi.completeOAuth)

describe('ConnectorOAuthPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    nav.query = ''
  })

  it('completes the authorization with the code and state, once', async () => {
    nav.query = 'code=test-code&state=test-state'
    completeOAuth.mockResolvedValue({ connector_id: 'connector:c1', ok: true, account: 'reader@example.test' })
    render(<ConnectorOAuthPage />)
    expect(screen.getByText('sourcesBatch.oauthWorking')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('sourcesBatch.oauthDone')).toBeInTheDocument())
    expect(completeOAuth).toHaveBeenCalledTimes(1)
    expect(completeOAuth).toHaveBeenCalledWith('test-state', 'test-code')
    expect(screen.getByText('sourcesBatch.account')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'sourcesBatch.backToConnectors' })).toHaveAttribute(
      'href',
      '/settings/connectors'
    )
  })

  it('shows the server error when completing fails', async () => {
    nav.query = 'code=test-code&state=stale-state'
    completeOAuth.mockRejectedValue({ response: { data: { detail: 'This authorization has expired' } } })
    render(<ConnectorOAuthPage />)
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('This authorization has expired')
    )
    expect(screen.getByText('sourcesBatch.oauthFailed')).toBeInTheDocument()
  })

  it('shows a refusal from the provider without calling the API', () => {
    nav.query = 'error=access_denied&state=test-state'
    render(<ConnectorOAuthPage />)
    expect(screen.getByRole('alert')).toHaveTextContent('sourcesBatch.oauthDenied')
    expect(completeOAuth).not.toHaveBeenCalled()
  })

  it('explains a callback without a code', () => {
    nav.query = 'state=test-state'
    render(<ConnectorOAuthPage />)
    expect(screen.getByRole('alert')).toHaveTextContent('sourcesBatch.oauthMissing')
    expect(completeOAuth).not.toHaveBeenCalled()
  })
})
