import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { NotebookChatSettingsDialog } from './NotebookChatSettingsDialog'
import { NotebookChatSettingsButton } from './NotebookChatSettingsButton'
import {
  chatSettingsApi,
  type ChatPreset,
  type ChatSettings,
  type NotebookChatOptions,
  type NotebookChatSettings,
} from '@/lib/api/chat-settings'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/api/chat-settings', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api/chat-settings')>()
  return {
    ...actual,
    chatSettingsApi: {
      getDefaults: vi.fn(),
      getNotebook: vi.fn(),
      updateNotebook: vi.fn(),
      listPresets: vi.fn(),
      createPreset: vi.fn(),
    },
  }
})

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const NOTEBOOK = 'notebook:abc'

const defaults: ChatSettings = {
  retrieval_mode: 'auto',
  top_k: 8,
  threshold: 'off',
  rerank: 'off',
  documents_only: false,
  instructions: 'Answer in English.',
  preset_id: null,
  auto_token_budget: 24000,
  background_completion: true,
}

const noOptions: NotebookChatOptions = {
  retrieval_mode: null,
  top_k: null,
  threshold: null,
  rerank: null,
  documents_only: null,
  instructions: null,
  preset_id: null,
}

const tutor: ChatPreset = {
  id: 'chat_preset:tutor',
  name: 'Tutor',
  instructions: 'Explain step by step.',
  created: '',
  updated: '',
}

const response = (options: NotebookChatOptions): NotebookChatSettings => ({
  notebook_id: NOTEBOOK,
  options,
  effective: {
    retrieval_mode: options.retrieval_mode ?? 'auto',
    top_k: options.top_k ?? 8,
    threshold: options.threshold ?? 'off',
    rerank: options.rerank ?? 'off',
    documents_only: options.documents_only ?? false,
    instructions: options.instructions ?? '',
    auto_token_budget: 24000,
    background_completion: true,
  },
})

function renderDialog(onOpenChange = vi.fn()) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <NotebookChatSettingsDialog notebookId={NOTEBOOK} open onOpenChange={onOpenChange} />
    </QueryClientProvider>,
  )
  return onOpenChange
}

describe('NotebookChatSettingsDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(chatSettingsApi.getDefaults).mockResolvedValue(defaults)
    vi.mocked(chatSettingsApi.getNotebook).mockResolvedValue(response(noOptions))
    vi.mocked(chatSettingsApi.listPresets).mockResolvedValue([tutor])
    vi.mocked(chatSettingsApi.updateNotebook).mockImplementation(async (_id, options) =>
      response(options),
    )
  })

  it('shows the defaults for fields left on default', async () => {
    renderDialog()
    const topK = await screen.findByLabelText('chatFeatures.notebookSettings.topKLabel')
    expect(topK).toHaveValue(null)
    expect(topK).toHaveAttribute('placeholder', '8')
    // Every select on "use default" shows the default's label.
    expect(screen.getAllByText('chatFeatures.notebookSettings.useDefault').length).toBeGreaterThan(
      3,
    )
    expect(screen.getByText('chatFeatures.notebookSettings.instructionsDefaultHint')).toBeInTheDocument()
  })

  it('saves the changed fields and keeps the rest on default', async () => {
    const onOpenChange = renderDialog()
    fireEvent.change(await screen.findByLabelText('chatFeatures.notebookSettings.topKLabel'), {
      target: { value: '99' },
    })
    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.instructionsLabel'), {
      target: { value: '  Be brief.  ' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() =>
      expect(chatSettingsApi.updateNotebook).toHaveBeenCalledWith(NOTEBOOK, {
        ...noOptions,
        top_k: 40,
        instructions: 'Be brief.',
      }),
    )
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('resets every field to the default', async () => {
    vi.mocked(chatSettingsApi.getNotebook).mockResolvedValue(
      response({ ...noOptions, retrieval_mode: 'hybrid', top_k: 12, documents_only: true }),
    )
    renderDialog()
    expect(await screen.findByLabelText('chatFeatures.notebookSettings.topKLabel')).toHaveValue(12)
    fireEvent.click(screen.getByText('chatFeatures.notebookSettings.resetToDefaults'))
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() =>
      expect(chatSettingsApi.updateNotebook).toHaveBeenCalledWith(NOTEBOOK, noOptions),
    )
  })

  it('shows the instructions of the chosen preset', async () => {
    vi.mocked(chatSettingsApi.getNotebook).mockResolvedValue(
      response({ ...noOptions, preset_id: tutor.id }),
    )
    renderDialog()
    expect(await screen.findByTestId('preset-instructions')).toHaveTextContent(
      'Explain step by step.',
    )
    expect(screen.queryByLabelText('chatFeatures.notebookSettings.instructionsLabel')).toBeNull()
  })

  it('saves the typed instructions as a new preset and selects it', async () => {
    const created: ChatPreset = { ...tutor, id: 'chat_preset:new', name: 'Brief', instructions: 'Be brief.' }
    vi.mocked(chatSettingsApi.createPreset).mockResolvedValue(created)
    renderDialog()
    fireEvent.change(
      await screen.findByLabelText('chatFeatures.notebookSettings.instructionsLabel'),
      { target: { value: 'Be brief.' } },
    )
    fireEvent.click(screen.getByText('chatFeatures.notebookSettings.saveAsPreset'))
    const name = screen.getByLabelText('chatFeatures.notebookSettings.presetNameLabel')
    fireEvent.change(name, { target: { value: 'Brief' } })
    vi.mocked(chatSettingsApi.listPresets).mockResolvedValue([tutor, created])
    fireEvent.keyDown(name, { key: 'Enter' })

    await waitFor(() =>
      expect(chatSettingsApi.createPreset).toHaveBeenCalledWith({
        name: 'Brief',
        instructions: 'Be brief.',
      }),
    )
    // The new preset is selected, so its text replaces the text box.
    await waitFor(() =>
      expect(screen.queryByLabelText('chatFeatures.notebookSettings.instructionsLabel')).toBeNull(),
    )
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() =>
      expect(chatSettingsApi.updateNotebook).toHaveBeenCalledWith(NOTEBOOK, {
        ...noOptions,
        instructions: 'Be brief.',
        preset_id: 'chat_preset:new',
      }),
    )
  })
})

describe('NotebookChatSettingsButton', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(chatSettingsApi.getDefaults).mockResolvedValue(defaults)
    vi.mocked(chatSettingsApi.getNotebook).mockResolvedValue(response(noOptions))
    vi.mocked(chatSettingsApi.listPresets).mockResolvedValue([])
  })

  it('loads nothing until opened, then opens the dialog', async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={queryClient}>
        <NotebookChatSettingsButton notebookId={NOTEBOOK} />
      </QueryClientProvider>,
    )
    expect(chatSettingsApi.getNotebook).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'chatFeatures.notebookSettings.openButton' }))
    expect(await screen.findByText('chatFeatures.notebookSettings.dialogTitle')).toBeInTheDocument()
    expect(chatSettingsApi.getNotebook).toHaveBeenCalledWith(NOTEBOOK)
  })
})
