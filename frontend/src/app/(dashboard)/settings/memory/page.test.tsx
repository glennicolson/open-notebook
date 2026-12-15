import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import MemorySettingsPage from './page'
import type { Memory, MemorySettings } from '@/lib/api/memory'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/components/layout/AppShell', () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

const updateSettings = vi.fn()
const createMemory = vi.fn()
const updateMemory = vi.fn()
const deleteMemory = vi.fn()
const deleteAll = vi.fn()
let settings: MemorySettings
let memories: Memory[]
const useMemoriesSpy = vi.fn()

vi.mock('@/lib/hooks/use-memory', () => ({
  useMemorySettings: () => ({ data: settings }),
  useUpdateMemorySettings: () => ({ mutate: updateSettings, isPending: false }),
  useMemories: (q: string) => {
    useMemoriesSpy(q)
    return { data: memories, isLoading: false }
  },
  useCreateMemory: () => ({ mutate: createMemory, isPending: false }),
  useUpdateMemory: () => ({ mutate: updateMemory, isPending: false }),
  useDeleteMemory: () => ({ mutate: deleteMemory, isPending: false }),
  useDeleteAllMemories: () => ({ mutate: deleteAll, isPending: false }),
}))

const memory = (overrides: Partial<Memory> = {}): Memory => ({
  id: 'chat_memory:1',
  content: 'I prefer metric units',
  enabled: true,
  origin: 'chat_session:abc',
  created_by: null,
  created: '2026-12-01T10:00:00Z',
  updated: '2026-12-01T10:00:00Z',
  has_embedding: true,
  ...overrides,
})

describe('MemorySettingsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    settings = { enabled: false, auto_capture: true, max_in_prompt: 5 }
    memories = [
      memory(),
      memory({ id: 'chat_memory:2', content: 'My dog is called Rex', enabled: false, origin: 'manual' }),
    ]
  })

  it('shows the opt-in switch, the off notice and the stored memories', () => {
    render(<MemorySettingsPage />)
    expect(screen.getByText('chatFeatures.memory.enabledLabel')).toBeInTheDocument()
    expect(screen.getByTestId('memory-off-notice')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.memory.privacyNote')).toBeInTheDocument()
    expect(screen.getAllByTestId('memory-row')).toHaveLength(2)
    expect(screen.getByText('chatFeatures.memory.fromChat')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.memory.addedManually')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.memory.paused')).toBeInTheDocument()
  })

  it('turns memory on', () => {
    render(<MemorySettingsPage />)
    const optIn = screen.getByText('chatFeatures.memory.enabledLabel').closest('label')!
    fireEvent.click(optIn.querySelector('button')!)
    expect(updateSettings).toHaveBeenCalledWith({ enabled: true })
  })

  it('adds a memory and clamps the per-answer limit', () => {
    settings = { ...settings, enabled: true }
    render(<MemorySettingsPage />)
    fireEvent.change(screen.getByLabelText('chatFeatures.memory.addPlaceholder'), {
      target: { value: '  I cite in APA style ' },
    })
    fireEvent.click(screen.getByText('common.add'))
    expect(createMemory).toHaveBeenCalledWith('I cite in APA style', expect.anything())

    const limit = screen.getByRole('spinbutton')
    fireEvent.change(limit, { target: { value: '50' } })
    fireEvent.blur(limit)
    expect(updateSettings).toHaveBeenCalledWith({ max_in_prompt: 20 })
  })

  it('edits, pauses and deletes one memory', () => {
    render(<MemorySettingsPage />)
    fireEvent.click(screen.getAllByLabelText('chatFeatures.memory.editMemory')[0])
    fireEvent.change(screen.getByDisplayValue('I prefer metric units'), {
      target: { value: 'I prefer imperial units' },
    })
    fireEvent.click(screen.getByLabelText('common.save'))
    expect(updateMemory).toHaveBeenCalledWith(
      { id: 'chat_memory:1', data: { content: 'I prefer imperial units' } },
      expect.anything(),
    )

    fireEvent.click(screen.getAllByLabelText('chatFeatures.memory.useMemory')[0])
    expect(updateMemory).toHaveBeenCalledWith({ id: 'chat_memory:1', data: { enabled: false } })

    fireEvent.click(screen.getAllByLabelText('chatFeatures.memory.deleteMemory')[1])
    expect(deleteMemory).toHaveBeenCalledWith('chat_memory:2')
  })

  it('asks before deleting everything', async () => {
    render(<MemorySettingsPage />)
    fireEvent.click(screen.getByText('chatFeatures.memory.deleteAll'))
    expect(deleteAll).not.toHaveBeenCalled()
    expect(await screen.findByText('chatFeatures.memory.deleteAllTitle')).toBeInTheDocument()
    const buttons = screen.getAllByText('chatFeatures.memory.deleteAll')
    fireEvent.click(buttons[buttons.length - 1])
    expect(deleteAll).toHaveBeenCalled()
  })

  it('shows the empty state and searches after a pause', async () => {
    memories = []
    render(<MemorySettingsPage />)
    expect(screen.getByText('chatFeatures.memory.empty')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('chatFeatures.memory.searchPlaceholder'), {
      target: { value: 'dog' },
    })
    await waitFor(() => expect(useMemoriesSpy).toHaveBeenLastCalledWith('dog'))
    expect(screen.getByText('chatFeatures.memory.emptySearch')).toBeInTheDocument()
  })
})
