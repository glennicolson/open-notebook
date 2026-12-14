/**
 * Built-in episode formats, as the episode profile form offers them.
 *
 * Ids and speaker limits mirror `PODCAST_FORMATS` in
 * open_notebook/podcasts/formats.py; keep the two in step. A profile without
 * a format (`null`) is the default free-form conversation.
 */
export interface PodcastFormatOption {
  /** Stored on the episode profile; null clears it (default conversation). */
  id: string | null
  labelKey: string
  descriptionKey: string
  minSpeakers: number
  maxSpeakers: number
}

export const PODCAST_FORMAT_OPTIONS: PodcastFormatOption[] = [
  {
    id: null,
    labelKey: 'podcasts.formatDefault',
    descriptionKey: 'podcasts.formatDefaultDesc',
    minSpeakers: 1,
    maxSpeakers: 4,
  },
  {
    id: 'narration',
    labelKey: 'podcasts.formatNarration',
    descriptionKey: 'podcasts.formatNarrationDesc',
    minSpeakers: 1,
    maxSpeakers: 1,
  },
  {
    id: 'paper_walkthrough',
    labelKey: 'podcasts.formatPaperWalkthrough',
    descriptionKey: 'podcasts.formatPaperWalkthroughDesc',
    minSpeakers: 1,
    maxSpeakers: 4,
  },
  {
    id: 'daily_briefing',
    labelKey: 'podcasts.formatDailyBriefing',
    descriptionKey: 'podcasts.formatDailyBriefingDesc',
    minSpeakers: 1,
    maxSpeakers: 4,
  },
  {
    id: 'debate',
    labelKey: 'podcasts.formatDebate',
    descriptionKey: 'podcasts.formatDebateDesc',
    minSpeakers: 2,
    maxSpeakers: 4,
  },
]

/** The option for a stored format; undefined for one this UI does not know. */
export function findPodcastFormat(format: string | null | undefined): PodcastFormatOption | undefined {
  return PODCAST_FORMAT_OPTIONS.find((option) => option.id === (format || null))
}

/** i18n key of the speaker requirement a format has, if it has one. */
export function formatSpeakerHintKey(option: PodcastFormatOption): string | null {
  if (option.maxSpeakers === 1) return 'podcasts.formatSpeakersExactlyOne'
  if (option.minSpeakers >= 2) return 'podcasts.formatSpeakersAtLeastTwo'
  return null
}

/** Whether a speaker profile with `speakerCount` speakers can carry the format. */
export function speakersFitFormat(option: PodcastFormatOption, speakerCount: number): boolean {
  return speakerCount >= option.minSpeakers && speakerCount <= option.maxSpeakers
}
