import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import type { ArtifactVersion } from '@/lib/types/artifacts'
import { ArtifactVersionsPanel } from './ArtifactVersionsPanel'

const revise = vi.fn()
const restore = vi.fn()
let versions: ArtifactVersion[]
const contents: Record<number, string | null> = {}

vi.mock('@/lib/hooks/use-artifacts', () => ({
  useArtifactVersions: () => ({ data: versions, isPending: false }),
  useArtifactVersion: (_id: string, number: number) => ({
    data: { number, content: contents[number] },
    isPending: false,
  }),
  useReviseArtifact: () => ({ mutate: revise, isPending: false }),
  useRestoreArtifactVersion: () => ({ mutate: restore, isPending: false }),
}))

const version = (number: number, extra: Partial<ArtifactVersion> = {}): ArtifactVersion => ({
  number, title: `Report v${number}`, current: false, files: [], meta: {},
  created: `2026-01-0${number} 10:00:00`, ...extra,
})

const artifact = { id: 'generated_artifact:1', status: 'completed' as const, version: 3 }

describe('ArtifactVersionsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    versions = [
      version(3, { current: true, restored_from: 1 }),
      version(2, { revision_instruction: 'Make it shorter' }),
      version(1),
    ]
    contents[1] = '# Report\nLong intro\nEnd'
    contents[2] = '# Report\nShort intro\nEnd'
    contents[3] = '# Report\nLong intro\nEnd'
  })

  it('lists the versions with what made each one', () => {
    render(<ArtifactVersionsPanel artifact={artifact} />)
    const rows = within(screen.getAllByRole('list')[0]).getAllByRole('listitem')
    expect(rows).toHaveLength(3)
    expect(within(rows[0]).getByText('outputs.versions.current')).toBeInTheDocument()
    expect(within(rows[0]).getByText('outputs.versions.restoredFrom')).toBeInTheDocument()
    expect(within(rows[0]).queryByRole('button')).toBeNull()
    expect(within(rows[1]).getByText('Make it shorter')).toBeInTheDocument()
    expect(within(rows[2]).getByText('outputs.versions.firstVersion')).toBeInTheDocument()
  })

  it('restores an older version after confirmation', () => {
    const onChanged = vi.fn()
    restore.mockImplementation((_variables, options) => options.onSuccess())
    render(<ArtifactVersionsPanel artifact={artifact} onChanged={onChanged} />)
    const rows = within(screen.getAllByRole('list')[0]).getAllByRole('listitem')
    fireEvent.click(within(rows[1]).getByRole('button', { name: /outputs.versions.restore/ }))
    expect(restore).not.toHaveBeenCalled()

    const dialog = screen.getByRole('alertdialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'outputs.versions.restore' }))
    expect(restore.mock.calls[0][0]).toEqual({ id: 'generated_artifact:1', number: 2 })
    expect(onChanged).toHaveBeenCalled()
  })

  it('sends a revision instruction', () => {
    render(<ArtifactVersionsPanel artifact={artifact} />)
    const button = screen.getByRole('button', { name: 'outputs.versions.revise' })
    expect(button).toBeDisabled()
    fireEvent.change(screen.getByLabelText('outputs.versions.reviseLabel'), { target: { value: '  Add a summary  ' } })
    fireEvent.click(button)
    expect(revise.mock.calls[0][0]).toEqual({ id: 'generated_artifact:1', instruction: 'Add a summary' })
  })

  it('cannot revise or restore while a new version is being made', () => {
    render(<ArtifactVersionsPanel artifact={{ ...artifact, status: 'running' }} />)
    expect(screen.getByLabelText('outputs.versions.reviseLabel')).toBeDisabled()
    expect(screen.getByText('outputs.versions.busy')).toBeInTheDocument()
    for (const button of screen.getAllByRole('button', { name: /outputs.versions.restore/ })) {
      expect(button).toBeDisabled()
    }
  })

  it('compares the two newest versions line by line', () => {
    render(<ArtifactVersionsPanel artifact={artifact} />)
    fireEvent.click(screen.getByRole('button', { name: 'outputs.versions.compare' }))
    const diff = screen.getByTestId('version-diff')
    const removed = diff.querySelectorAll('[data-op="remove"]')
    const added = diff.querySelectorAll('[data-op="add"]')
    expect(removed).toHaveLength(1)
    expect(removed[0]).toHaveTextContent('Short intro')
    expect(added).toHaveLength(1)
    expect(added[0]).toHaveTextContent('Long intro')
  })

  it('says when there is no text to compare', () => {
    contents[2] = null
    contents[3] = null
    render(<ArtifactVersionsPanel artifact={artifact} />)
    fireEvent.click(screen.getByRole('button', { name: 'outputs.versions.compare' }))
    expect(screen.getByText('outputs.versions.compareNoText')).toBeInTheDocument()
  })
})
