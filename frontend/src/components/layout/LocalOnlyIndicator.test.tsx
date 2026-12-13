import { render, screen } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { LocalOnlyIndicator } from './LocalOnlyIndicator'
import { usePrivacyStatus } from '@/lib/hooks/use-privacy'

vi.mock('@/components/ui/tooltip', () => ({
  Tooltip: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  TooltipContent: () => null,
}))

vi.mock('@/lib/hooks/use-privacy', () => ({
  usePrivacyStatus: vi.fn(),
}))

const mockStatus = (data: unknown) =>
  vi.mocked(usePrivacyStatus).mockReturnValue({ data } as ReturnType<typeof usePrivacyStatus>)

describe('LocalOnlyIndicator', () => {
  it('links to the privacy page while local-only mode is on', () => {
    mockStatus({ local_only: true })
    render(<LocalOnlyIndicator />)
    const indicator = screen.getByTestId('local-only-indicator')
    expect(indicator.getAttribute('href')).toBe('/privacy')
    expect(indicator.textContent).toBe('privacy.indicator')
    expect(indicator.getAttribute('aria-label')).toBe('privacy.indicatorTooltip')
  })

  it('keeps the icon and the accessible name when the sidebar is collapsed', () => {
    mockStatus({ local_only: true })
    render(<LocalOnlyIndicator collapsed />)
    const indicator = screen.getByTestId('local-only-indicator')
    expect(indicator.textContent).toBe('')
    expect(indicator.querySelector('svg')).not.toBeNull()
    expect(indicator.getAttribute('aria-label')).toBe('privacy.indicatorTooltip')
  })

  it('renders nothing when local-only mode is off', () => {
    mockStatus({ local_only: false })
    const { container } = render(<LocalOnlyIndicator />)
    expect(container.innerHTML).toBe('')
  })

  it('renders nothing while the status is unknown', () => {
    mockStatus(undefined)
    const { container } = render(<LocalOnlyIndicator />)
    expect(container.innerHTML).toBe('')
  })
})
