import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'

import { SharingBadge, SharingControls } from './SharingControls'
import type { LibrarySharing } from '@/lib/types/shared-library'
import { canChangeItem, sharingOf } from '@/lib/types/shared-library'

const { setVisibility, copyItem, role } = vi.hoisted(() => ({
  setVisibility: vi.fn(),
  copyItem: vi.fn(),
  role: { canWrite: true },
}))

vi.mock('@/lib/hooks/use-shared-library', () => ({
  useSetItemVisibility: () => ({ mutate: setVisibility, isPending: false }),
  useCopyItem: () => ({ mutate: copyItem, isPending: false }),
}))
vi.mock('@/lib/hooks/use-accounts', () => ({
  useAccountRole: () => role,
}))

const base: LibrarySharing = {
  visibility: 'private',
  owner_id: 'user:me',
  owner_name: 'Me',
  is_mine: true,
  can_edit: true,
  can_publish: true,
  copied_from: null,
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  role.canWrite = true
})

describe('sharingOf / canChangeItem', () => {
  it('reads the sharing block and defaults to changeable without one', () => {
    expect(sharingOf({ id: 'x' })).toBeNull()
    expect(sharingOf(null)).toBeNull()
    expect(canChangeItem({ id: 'x' })).toBe(true)
    expect(canChangeItem({ id: 'x', sharing: { ...base, can_edit: false } })).toBe(false)
  })
})

describe('SharingBadge', () => {
  it.each([
    [{ ...base }, 'collab.sharedLibrary.onlyYou'],
    [{ ...base, visibility: 'instance' as const }, 'collab.sharedLibrary.sharedByYou'],
    [{ ...base, is_mine: false, visibility: 'instance' as const, owner_name: 'Ada' }, 'collab.sharedLibrary.sharedBy'],
    [{ ...base, is_mine: false, visibility: 'instance' as const, owner_id: null, owner_name: null }, 'collab.sharedLibrary.sharedWithEveryone'],
    [{ ...base, is_mine: false, owner_name: null }, 'collab.sharedLibrary.privateToOwner'],
  ])('labels %# correctly', (sharing, key) => {
    render(<SharingBadge sharing={sharing} />)
    expect(screen.getByTestId('sharing-badge').textContent).toContain(key)
  })

  it('shows nothing without sharing', () => {
    const { container } = render(<SharingBadge sharing={null} />)
    expect(container.textContent).toBe('')
  })
})

describe('SharingControls', () => {
  it('lets the owner publish a private item, and offers no copy', () => {
    render(<SharingControls kind="transformations" item={{ id: 't:1', sharing: base }} name="Quotes" />)
    fireEvent.click(screen.getByRole('button', { name: 'collab.sharedLibrary.publishNamed' }))
    expect(setVisibility).toHaveBeenCalledWith({ id: 't:1', visibility: 'instance' })
    expect(screen.queryByRole('button', { name: 'collab.sharedLibrary.copyNamed' })).toBeNull()
  })

  it('unpublishes a shared item', () => {
    render(
      <SharingControls
        kind="agents"
        item={{ id: 'a:1', sharing: { ...base, visibility: 'instance' } }}
        name="Scout"
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'collab.sharedLibrary.unpublishNamed' }))
    expect(setVisibility).toHaveBeenCalledWith({ id: 'a:1', visibility: 'private' })
  })

  it("offers others a copy of someone else's shared item, without publishing", () => {
    const sharing = { ...base, is_mine: false, can_edit: false, can_publish: false, visibility: 'instance' as const }
    render(<SharingControls kind="speaker-profiles" item={{ id: 's:1', sharing }} name="Hosts" />)
    expect(screen.queryByRole('button', { name: 'collab.sharedLibrary.publishNamed' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'collab.sharedLibrary.copyNamed' }))
    expect(copyItem).toHaveBeenCalledWith('s:1')
  })

  it('offers viewers no copy', () => {
    role.canWrite = false
    const sharing = { ...base, is_mine: false, can_edit: false, can_publish: false, visibility: 'instance' as const }
    render(<SharingControls kind="agents" item={{ id: 'a:2', sharing }} name="Scout" />)
    expect(screen.queryByRole('button', { name: 'collab.sharedLibrary.copyNamed' })).toBeNull()
  })

  it('renders nothing for items without a sharing block', () => {
    const { container } = render(<SharingControls kind="agents" item={{ id: 'a:3' }} name="Old" />)
    expect(container.innerHTML).toBe('')
  })
})
