import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import ChatSettingsPage from './page'
import { chatSettingsApi, type ChatPreset, type ChatSettings } from '@/lib/api/chat-settings'
import { modelsApi } from '@/lib/api/models'
import type { Model } from '@/lib/types/models'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/components/layout/AppShell', () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

// The real selector lists models from the API; a text field is enough here.
vi.mock('@/components/common/ModelSelector', () => ({
  ModelSelector: ({
    label,
    value,
    onChange,
  }: {
    label?: string
    value: string
    onChange: (value: string) => void
  }) => <input aria-label={label} value={value} onChange={(event) => onChange(event.target.value)} />,
}))

vi.mock('@/lib/api/chat-settings', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api/chat-settings')>()
  return {
    ...actual,
    chatSettingsApi: {
      getDefaults: vi.fn(),
      updateDefaults: vi.fn(),
      listPresets: vi.fn(),
      createPreset: vi.fn(),
      updatePreset: vi.fn(),
      deletePreset: vi.fn(),
      getRouting: vi.fn(),
      updateRouting: vi.fn(),
      previewRouting: vi.fn(),
      getVisionOverrides: vi.fn(),
      updateVisionOverrides: vi.fn(),
    },
  }
})

vi.mock('@/lib/api/models', () => ({
  modelsApi: { list: vi.fn() },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const defaults: ChatSettings = {
  retrieval_mode: 'auto',
  top_k: 8,
  threshold: 'off',
  rerank: 'off',
  documents_only: false,
  instructions: '',
  preset_id: null,
  auto_token_budget: 24000,
  background_completion: true,
}

const tutor: ChatPreset = {
  id: 'chat_preset:tutor',
  name: 'Tutor',
  instructions: 'Explain step by step.',
  created: '',
  updated: '',
}

const model = (id: string, name: string, type: Model['type'] = 'language'): Model => ({
  id,
  name,
  provider: 'openai',
  type,
  created: '',
  updated: '',
})

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <ChatSettingsPage />
    </QueryClientProvider>,
  )
}

const checkboxFor = (labelKey: string) =>
  screen.getByText(labelKey).closest('label')!.querySelector('button')!

describe('ChatSettingsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(chatSettingsApi.getDefaults).mockResolvedValue(defaults)
    vi.mocked(chatSettingsApi.updateDefaults).mockImplementation(async (data) => ({
      ...defaults,
      ...data,
    }) as ChatSettings)
    vi.mocked(chatSettingsApi.listPresets).mockResolvedValue([tutor])
    vi.mocked(chatSettingsApi.createPreset).mockResolvedValue({ ...tutor, id: 'chat_preset:new' })
    vi.mocked(chatSettingsApi.updatePreset).mockResolvedValue(tutor)
    vi.mocked(chatSettingsApi.deletePreset).mockResolvedValue(undefined)
    vi.mocked(chatSettingsApi.getRouting).mockResolvedValue({
      enabled: false,
      fast_model: 'model:fast',
      strong_model: 'model:strong',
      classifier: 'rules',
      classifier_model: null,
    })
    vi.mocked(chatSettingsApi.updateRouting).mockImplementation(async (data) => ({
      enabled: data.enabled ?? false,
      fast_model: 'model:fast',
      strong_model: 'model:strong',
      classifier: 'rules',
      classifier_model: null,
    }))
    vi.mocked(chatSettingsApi.getVisionOverrides).mockResolvedValue({ 'model:fast': true })
    vi.mocked(modelsApi.list).mockResolvedValue([
      model('model:fast', 'Fast one'),
      model('model:strong', 'Strong one'),
      model('model:embed', 'Embedder', 'embedding'),
    ])
  })

  it('saves the default answer settings', async () => {
    renderPage()
    expect(screen.getByText('chatFeatures.notebookSettings.pageTitle')).toBeInTheDocument()
    const topK = await screen.findByLabelText('chatFeatures.notebookSettings.topKLabel')
    fireEvent.change(topK, { target: { value: '12' } })
    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.tokenBudgetLabel'), {
      target: { value: '50' },
    })
    fireEvent.click(checkboxFor('chatFeatures.notebookSettings.backgroundLabel'))
    fireEvent.click(checkboxFor('chatFeatures.notebookSettings.documentsOnlyLabel'))
    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.instructionsLabel'), {
      target: { value: ' Cite sources. ' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    await waitFor(() =>
      expect(chatSettingsApi.updateDefaults).toHaveBeenCalledWith({
        ...defaults,
        top_k: 12,
        auto_token_budget: 1000,
        background_completion: false,
        documents_only: true,
        instructions: 'Cite sources.',
      }),
    )
  })

  it('creates, edits and deletes presets', async () => {
    renderPage()
    expect(await screen.findByText('Tutor')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.presetNameLabel'), {
      target: { value: ' Reviewer ' },
    })
    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.presetInstructionsLabel'), {
      target: { value: 'Point out weak arguments.' },
    })
    fireEvent.click(screen.getByText('chatFeatures.notebookSettings.createPreset'))
    await waitFor(() =>
      expect(chatSettingsApi.createPreset).toHaveBeenCalledWith({
        name: 'Reviewer',
        instructions: 'Point out weak arguments.',
      }),
    )

    const row = screen.getByTestId('chat-preset-row')
    fireEvent.click(within(row).getByLabelText('chatFeatures.notebookSettings.editPreset'))
    fireEvent.change(within(row).getByDisplayValue('Tutor'), { target: { value: 'Patient tutor' } })
    fireEvent.click(within(row).getByText('common.save'))
    await waitFor(() =>
      expect(chatSettingsApi.updatePreset).toHaveBeenCalledWith(tutor.id, {
        name: 'Patient tutor',
        instructions: 'Explain step by step.',
      }),
    )

    await waitFor(() =>
      expect(
        within(screen.getByTestId('chat-preset-row')).getByLabelText(
          'chatFeatures.notebookSettings.deletePreset',
        ),
      ).toBeInTheDocument(),
    )
    fireEvent.click(
      within(screen.getByTestId('chat-preset-row')).getByLabelText(
        'chatFeatures.notebookSettings.deletePreset',
      ),
    )
    expect(chatSettingsApi.deletePreset).not.toHaveBeenCalled()
    expect(await screen.findByText('chatFeatures.notebookSettings.deletePresetTitle')).toBeInTheDocument()
    const buttons = screen.getAllByText('chatFeatures.notebookSettings.deletePreset')
    fireEvent.click(buttons[buttons.length - 1])
    await waitFor(() => expect(chatSettingsApi.deletePreset).toHaveBeenCalledWith(tutor.id))
  })

  it('turns routing on and changes a model', async () => {
    renderPage()
    await screen.findByText('chatFeatures.notebookSettings.routingEnabledLabel')
    fireEvent.click(checkboxFor('chatFeatures.notebookSettings.routingEnabledLabel'))
    await waitFor(() => expect(chatSettingsApi.updateRouting).toHaveBeenCalledWith({ enabled: true }))

    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.fastModelLabel'), {
      target: { value: 'model:other' },
    })
    await waitFor(() =>
      expect(chatSettingsApi.updateRouting).toHaveBeenCalledWith({ fast_model: 'model:other' }),
    )
  })

  it('tests the router and shows tier, model and reason', async () => {
    vi.mocked(chatSettingsApi.previewRouting).mockResolvedValue({
      enabled: false,
      decision: {
        model_id: 'model:strong',
        model_name: 'Strong one',
        provider: 'openai',
        tier: 'strong',
        reason: 'long multi-part question',
        classifier: 'rules',
      },
    })
    renderPage()
    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.testRouterPlaceholder'), {
      target: { value: 'Compare the two theories in depth' },
    })
    fireEvent.click(screen.getByText('chatFeatures.notebookSettings.testRouterButton'))

    const result = await screen.findByTestId('router-test-result')
    expect(chatSettingsApi.previewRouting).toHaveBeenCalledWith({
      question: 'Compare the two theories in depth',
    })
    expect(within(result).getByText('Strong one')).toBeInTheDocument()
    expect(within(result).getByText('chatFeatures.notebookSettings.tierStrong')).toBeInTheDocument()
    expect(within(result).getByText('chatFeatures.notebookSettings.testRouterReason')).toBeInTheDocument()
    expect(within(result).getByText('chatFeatures.notebookSettings.testRouterOff')).toBeInTheDocument()
  })

  it('says when no routing model is set', async () => {
    vi.mocked(chatSettingsApi.previewRouting).mockResolvedValue({ enabled: true, decision: null })
    renderPage()
    fireEvent.change(screen.getByLabelText('chatFeatures.notebookSettings.testRouterPlaceholder'), {
      target: { value: 'Hi' },
    })
    fireEvent.click(screen.getByText('chatFeatures.notebookSettings.testRouterButton'))
    expect(
      await screen.findByText('chatFeatures.notebookSettings.testRouterNoModels'),
    ).toBeInTheDocument()
    expect(screen.queryByText('chatFeatures.notebookSettings.testRouterOff')).toBeNull()
  })

  it('lists only language models for image support', async () => {
    renderPage()
    const rows = await screen.findAllByTestId('vision-row')
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getByText('Fast one')).toBeInTheDocument()
    expect(within(rows[0]).getByText('chatFeatures.notebookSettings.visionYes')).toBeInTheDocument()
    expect(within(rows[1]).getByText('chatFeatures.notebookSettings.visionAuto')).toBeInTheDocument()
    expect(screen.queryByText('Embedder')).toBeNull()
  })
})
