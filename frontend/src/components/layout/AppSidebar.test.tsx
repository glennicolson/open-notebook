/* eslint-disable @typescript-eslint/no-explicit-any */
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, afterEach } from 'vitest'
import { usePathname } from 'next/navigation'
import { AppSidebar } from './AppSidebar'
import { useSidebarStore } from '@/lib/stores/sidebar-store'

// Mock Tooltip components to avoid Radix UI async issues in tests
vi.mock('@/components/ui/tooltip', () => ({
  TooltipProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  Tooltip: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  TooltipTrigger: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  TooltipContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

// The sidebar's local-only indicator reads the privacy status.
const privacyStatus = vi.hoisted(() => ({ data: undefined as { local_only: boolean } | undefined }))
// The folder tree has its own tests (SidebarFolders.test.tsx).
vi.mock('@/components/folders/SidebarFolders', () => ({ SidebarFolders: () => null }))
vi.mock('@/components/comments/NotificationBell', () => ({ NotificationBell: () => null }))

vi.mock('@/lib/hooks/use-privacy', () => ({
  usePrivacyStatus: () => privacyStatus,
}))

// Account role decides the Account/Users entries and the create menu.
const role = vi.hoisted(() => ({
  multiUser: false,
  isAdmin: false,
  canManageInstance: true,
  canWrite: true,
}))
vi.mock('@/lib/hooks/use-accounts', () => ({
  useAccountRole: () => role,
}))

describe('AppSidebar', () => {
  afterEach(() => {
    vi.mocked(usePathname).mockReturnValue('')
    privacyStatus.data = undefined
    Object.assign(role, { multiUser: false, isAdmin: false, canManageInstance: true, canWrite: true })
  })

  it('hides the create menu from viewers', () => {
    const { rerender } = render(<AppSidebar />)
    expect(screen.queryByText('common.create')).not.toBeNull()

    Object.assign(role, { multiUser: true, canWrite: false })
    rerender(<AppSidebar />)
    expect(screen.queryByText('common.create')).toBeNull()
  })

  it('has one entry for all settings', () => {
    vi.mocked(usePathname).mockReturnValue('/settings/models')
    const { container } = render(<AppSidebar />)

    expect(container.querySelectorAll('a[href^="/settings"], a[href="/usage"], a[href="/privacy"]')).toHaveLength(1)
    const current = container.querySelector('[aria-current="page"]')
    expect(current?.getAttribute('href')).toBe('/settings')
    expect(current?.className).toContain('font-semibold')
  })

  it('leads accounts that are not admins to their own settings', () => {
    Object.assign(role, { multiUser: true, isAdmin: false, canManageInstance: false, canWrite: true })
    const { container } = render(<AppSidebar />)
    expect(container.querySelector('a[href="/settings/account"]')).not.toBeNull()
    expect(container.querySelector('a[href="/settings"]')).toBeNull()
  })

  it('shows the local-only indicator only while the mode is on', () => {
    const { rerender } = render(<AppSidebar />)
    expect(screen.queryByTestId('local-only-indicator')).toBeNull()

    privacyStatus.data = { local_only: true }
    rerender(<AppSidebar />)
    expect(screen.getByTestId('local-only-indicator')).toBeDefined()
  })

  it('renders correctly when expanded', () => {
    render(<AppSidebar />)

    // With mocked t() returning keys, check for translation key strings
    expect(screen.getByText('common.appName')).toBeDefined()
    expect(screen.getByText('navigation.sources')).toBeDefined()
    expect(screen.getByText('navigation.notebooks')).toBeDefined()
  })

  it('names the footer buttons, which are icons only', () => {
    render(<AppSidebar />)
    for (const name of ['navigation.theme', 'navigation.language', 'common.signOut']) {
      expect(screen.getByRole('button', { name })).toBeDefined()
    }
  })

  it('toggles collapse state when clicking handle', () => {
    const toggleCollapse = vi.fn()
    vi.mocked(useSidebarStore).mockReturnValue({
      isCollapsed: false,
      toggleCollapse,
    } as any)

    render(<AppSidebar />)

    fireEvent.click(screen.getByTestId('sidebar-toggle'))

    expect(toggleCollapse).toHaveBeenCalled()
  })

  it('shows collapsed view when isCollapsed is true', () => {
    vi.mocked(useSidebarStore).mockReturnValue({
      isCollapsed: true,
      toggleCollapse: vi.fn(),
    } as any)

    render(<AppSidebar />)

    // In collapsed mode, app name shouldn't be visible (as text)
    expect(screen.queryByText('common.appName')).toBeNull()
  })
})
