import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { EpisodeProfile, SpeakerProfile } from '@/lib/types/podcasts'
import { EpisodeProfileFormDialog } from './EpisodeProfileFormDialog'

// Radix form controls measure themselves via ResizeObserver, which jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

const { createProfile, updateProfile } = vi.hoisted(() => ({
  createProfile: vi.fn(),
  updateProfile: vi.fn(),
}))

vi.mock('@/lib/hooks/use-podcasts', () => ({
  useCreateEpisodeProfile: () => ({ mutateAsync: createProfile, isPending: false }),
  useUpdateEpisodeProfile: () => ({ mutateAsync: updateProfile, isPending: false }),
  useLanguages: () => ({ data: [] }),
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
  }) => (
    <input aria-label={label} value={value} onChange={(event) => onChange(event.target.value)} />
  ),
}))

const voice = (name: string) => ({ name, voice_id: name, backstory: '', personality: '' })

const solo: SpeakerProfile = {
  id: 'speaker_profile:solo',
  name: 'Solo',
  description: '',
  voice_model: 'model:voice',
  speakers: [voice('Ada')],
}
const duo: SpeakerProfile = {
  id: 'speaker_profile:duo',
  name: 'Duo',
  description: '',
  voice_model: 'model:voice',
  speakers: [voice('Ada'), voice('Grace')],
}

const existing: EpisodeProfile = {
  id: 'episode_profile:1',
  name: 'Paper club',
  description: 'Weekly',
  speaker_config: duo.id,
  outline_llm: 'model:outline',
  transcript_llm: 'model:transcript',
  language: null,
  format: 'paper_walkthrough',
  default_briefing: 'Explain the paper.',
  num_segments: 4,
  max_tokens: null,
}

const format = (key: string) => screen.getByRole('radio', { name: key })

function renderCreate(speakerProfiles: SpeakerProfile[] = [solo]) {
  const onOpenChange = vi.fn()
  render(
    <EpisodeProfileFormDialog mode="create" open onOpenChange={onOpenChange} speakerProfiles={speakerProfiles} />
  )
  fireEvent.change(screen.getByLabelText(/podcasts\.profileName/), { target: { value: 'Morning' } })
  fireEvent.change(screen.getByLabelText(/podcasts\.outlineModel/), { target: { value: 'model:outline' } })
  fireEvent.change(screen.getByLabelText(/podcasts\.transcriptModel/), { target: { value: 'model:transcript' } })
  fireEvent.change(screen.getByLabelText(/podcasts\.defaultBriefingTitle/), { target: { value: 'Keep it short.' } })
  return onOpenChange
}

function renderEdit(initialData: EpisodeProfile = existing) {
  const onOpenChange = vi.fn()
  render(
    <EpisodeProfileFormDialog
      mode="edit"
      open
      onOpenChange={onOpenChange}
      speakerProfiles={[solo, duo]}
      initialData={initialData}
    />
  )
  return onOpenChange
}

beforeEach(() => {
  vi.clearAllMocks()
  createProfile.mockResolvedValue({})
  updateProfile.mockResolvedValue({})
})

describe('EpisodeProfileFormDialog format selector', () => {
  it('offers the standard conversation and the four built-in formats, each described', () => {
    renderCreate()

    const options = screen.getAllByRole('radio')
    expect(options.map((option) => option.getAttribute('value'))).toEqual([
      '__default__',
      'narration',
      'paper_walkthrough',
      'daily_briefing',
      'debate',
    ])
    expect(format('podcasts.formatDefault')).toBeChecked()
    for (const key of [
      'podcasts.formatDefaultDesc',
      'podcasts.formatNarrationDesc',
      'podcasts.formatPaperWalkthroughDesc',
      'podcasts.formatDailyBriefingDesc',
      'podcasts.formatDebateDesc',
    ]) {
      expect(screen.getByText(new RegExp(key.replace('.', '\\.')))).toBeInTheDocument()
    }
  })

  it('sends the picked format when a profile is created', async () => {
    const onOpenChange = renderCreate()

    fireEvent.click(format('podcasts.formatDailyBriefing'))
    expect(format('podcasts.formatDailyBriefing')).toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'podcasts.createProfile' }))

    await waitFor(() => expect(createProfile).toHaveBeenCalledTimes(1))
    expect(createProfile).toHaveBeenCalledWith(
      expect.objectContaining({
        name: 'Morning',
        speaker_config: solo.id,
        format: 'daily_briefing',
      })
    )
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('sends no format for the standard conversation', async () => {
    renderCreate()

    fireEvent.click(screen.getByRole('button', { name: 'podcasts.createProfile' }))

    await waitFor(() => expect(createProfile).toHaveBeenCalledTimes(1))
    expect(createProfile.mock.calls[0][0]).toHaveProperty('format', null)
  })

  it('preselects the format of the profile being edited and keeps it on save', async () => {
    renderEdit()

    expect(format('podcasts.formatPaperWalkthrough')).toBeChecked()
    expect(format('podcasts.formatDefault')).not.toBeChecked()

    fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

    await waitFor(() => expect(updateProfile).toHaveBeenCalledTimes(1))
    expect(updateProfile).toHaveBeenCalledWith({
      profileId: existing.id,
      payload: expect.objectContaining({ format: 'paper_walkthrough' }),
    })
  })

  it('changes the format of an existing profile', async () => {
    renderEdit()

    fireEvent.click(format('podcasts.formatDebate'))
    fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

    await waitFor(() => expect(updateProfile).toHaveBeenCalledTimes(1))
    expect(updateProfile.mock.calls[0][0].payload).toHaveProperty('format', 'debate')
  })

  it('clears the format when the standard conversation is picked', async () => {
    renderEdit()

    fireEvent.click(format('podcasts.formatDefault'))
    fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

    await waitFor(() => expect(updateProfile).toHaveBeenCalledTimes(1))
    // An explicit null: the API drops the format only for a field it was sent.
    expect(updateProfile.mock.calls[0][0].payload).toHaveProperty('format', null)
  })

  it('treats a profile without a format as the standard conversation', () => {
    renderEdit({ ...existing, format: null })

    expect(format('podcasts.formatDefault')).toBeChecked()
  })

  it('states the speaker requirement of narration and debate as a hint', () => {
    renderCreate()

    expect(format('podcasts.formatNarration')).toHaveAccessibleDescription(
      'podcasts.formatNarrationDesc podcasts.formatSpeakersExactlyOne'
    )
    expect(format('podcasts.formatDebate')).toHaveAccessibleDescription(
      'podcasts.formatDebateDesc podcasts.formatSpeakersAtLeastTwo'
    )
    expect(format('podcasts.formatDailyBriefing')).toHaveAccessibleDescription(
      'podcasts.formatDailyBriefingDesc'
    )
  })

  it('warns, without blocking the save, when the speaker profile cannot carry the format', async () => {
    // One speaker selected: a debate needs two.
    renderCreate([solo, duo])
    expect(screen.queryByText('podcasts.formatSpeakerMismatch')).not.toBeInTheDocument()

    fireEvent.click(format('podcasts.formatDebate'))
    expect(screen.getByText('podcasts.formatSpeakerMismatch')).toBeInTheDocument()

    fireEvent.click(format('podcasts.formatNarration'))
    expect(screen.queryByText('podcasts.formatSpeakerMismatch')).not.toBeInTheDocument()

    fireEvent.click(format('podcasts.formatDebate'))
    fireEvent.click(screen.getByRole('button', { name: 'podcasts.createProfile' }))
    await waitFor(() => expect(createProfile).toHaveBeenCalledTimes(1))
    expect(createProfile.mock.calls[0][0]).toHaveProperty('format', 'debate')
  })
})
