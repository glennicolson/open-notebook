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

  it('hides Account and Users without user accounts', () => {
    const { container } = render(<AppSidebar />)
    expect(container.querySelector('a[href="/settings/account"]')).toBeNull()
    expect(container.querySelector('a[href="/settings/users"]')).toBeNull()
  })

  it('shows Users only to admins', () => {
    Object.assign(role, { multiUser: true, isAdmin: false })
    const { container, rerender } = render(<AppSidebar />)
    expect(container.querySelector('a[href="/settings/account"]')).not.toBeNull()
    expect(container.querySelector('a[href="/settings/users"]')).toBeNull()

    Object.assign(role, { isAdmin: true })
    rerender(<AppSidebar />)
    expect(container.querySelector('a[href="/settings/users"]')?.textContent).toBe('accounts.navUsers')
  })

  it('hides the create menu from viewers', () => {
    const { rerender } = render(<AppSidebar />)
    expect(screen.queryByText('common.create')).not.toBeNull()

    Object.assign(role, { multiUser: true, canWrite: false })
    rerender(<AppSidebar />)
    expect(screen.queryByText('common.create')).toBeNull()
  })

  it('links to the Usage and Privacy pages', () => {
    const { container } = render(<AppSidebar />)

    expect(container.querySelector('a[href="/usage"]')?.textContent).toBe('usage.navLabel')
    expect(container.querySelector('a[href="/privacy"]')?.textContent).toBe('privacy.navLabel')
  })

  it('hides instance-wide pages from accounts that are not admins', () => {
    Object.assign(role, { multiUser: true, isAdmin: false, canManageInstance: false, canWrite: true })
    const { container } = render(<AppSidebar />)

    expect(container.querySelector('a[href="/usage"]')).not.toBeNull()
    expect(container.querySelector('a[href="/privacy"]')).toBeNull()
    expect(container.querySelector('a[href="/settings/connectors"]')).toBeNull()
  })

  it('shows the local-only indicator only while the mode is on', () => {
    const { rerender } = render(<AppSidebar />)
    expect(screen.queryByTestId('local-only-indicator')).toBeNull()

    privacyStatus.data = { local_only: true }
    rerender(<AppSidebar />)
    expect(screen.getByTestId('local-only-indicator')).toBeDefined()
  })

  it('highlights only Models (not Settings) on the Models page', () => {
    vi.mocked(usePathname).mockReturnValue('/settings/models')

    const { container } = render(<AppSidebar />)

    const modelsButton = container.querySelector('a[href="/settings/models"] button')
    const settingsButton = container.querySelector('a[href="/settings"] button')

    expect(modelsButton?.className).toContain('font-semibold')
    expect(settingsButton?.className).toContain('font-medium')
    expect(settingsButton?.className).not.toContain('font-semibold')
  })

  it('renders correctly when expanded', () => {
    render(<AppSidebar />)

    // With mocked t() returning keys, check for translation key strings
    expect(screen.getByText('common.appName')).toBeDefined()
    expect(screen.getByText('navigation.sources')).toBeDefined()
    expect(screen.getByText('navigation.notebooks')).toBeDefined()
  })

  it('uses consistent spacing for expanded footer actions', () => {
    render(<AppSidebar />)

    const themeButton = screen.getByText('common.theme').closest('button')
    const languageButton = screen.getByText('common.language').closest('button')
    const signOutButton = screen.getByRole('button', { name: 'common.signOut' })

    expect(themeButton?.className.split(/\s+/)).toContain('px-3')

    for (const button of [themeButton, languageButton, signOutButton]) {
      expect(button?.className.split(/\s+/)).toContain('gap-2')
    }

    expect(themeButton?.querySelector(':scope > span.relative.size-4')).not.toBeNull()
    expect(signOutButton.className.split(/\s+/)).not.toContain('gap-3')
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
