import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { usePathname } from 'next/navigation'
import { SettingsNav } from './SettingsNav'

const role = vi.hoisted(() => ({ isAdmin: false, canManageInstance: true }))
vi.mock('@/lib/hooks/use-accounts', () => ({ useAccountRole: () => role }))

const hrefs = () =>
  within(screen.getByRole('navigation')).getAllByRole('link').map((link) => link.getAttribute('href'))

describe('SettingsNav', () => {
  afterEach(() => {
    vi.mocked(usePathname).mockReturnValue('')
    Object.assign(role, { isAdmin: false, canManageInstance: true })
  })

  it('marks only the current page', () => {
    vi.mocked(usePathname).mockReturnValue('/settings/models')
    render(<SettingsNav />)
    const current = screen.getAllByRole('link').filter((link) => link.getAttribute('aria-current'))
    expect(current.map((link) => link.getAttribute('href'))).toEqual(['/settings/models'])
    expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('/settings/models')
  })

  it('shows Users only to admins with accounts', () => {
    const { rerender } = render(<SettingsNav />)
    expect(hrefs()).not.toContain('/settings/users')
    Object.assign(role, { isAdmin: true })
    rerender(<SettingsNav />)
    expect(hrefs()).toContain('/settings/users')
  })

  it('hides instance-wide pages from accounts that are not admins', () => {
    Object.assign(role, { canManageInstance: false })
    render(<SettingsNav />)
    expect(hrefs()).toEqual([
      '/settings/account',
      '/settings/memory',
      '/settings/models',
      '/settings/chat',
      '/integrations',
      '/usage',
      '/advanced',
    ])
  })

  it('names every page once', () => {
    render(<SettingsNav />)
    fireEvent.focus(screen.getByRole('combobox'))
    const all = hrefs()
    expect(new Set(all).size).toBe(all.length)
  })
})
