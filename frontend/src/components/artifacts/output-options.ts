import type { ArtifactOptions } from '@/lib/types/artifacts'

/** Choices offered for Studio outputs that draw images, narrate or read files. */

export type ImageSize = NonNullable<ArtifactOptions['image_size']>
export type ImageQuality = NonNullable<ArtifactOptions['image_quality']>
export type VideoFormat = NonNullable<ArtifactOptions['format']>

export const IMAGE_SIZES: Array<{ value: ImageSize; key: string }> = [
  { value: '1024x1024', key: 'outputs.generate.sizeSquare' },
  { value: '1536x1024', key: 'outputs.generate.sizeLandscape' },
  { value: '1024x1536', key: 'outputs.generate.sizePortrait' },
]

export const IMAGE_QUALITIES: Array<{ value: ImageQuality; key: string }> = [
  { value: 'auto', key: 'outputs.generate.qualityAuto' },
  { value: 'low', key: 'outputs.generate.qualityLow' },
  { value: 'medium', key: 'outputs.generate.qualityMedium' },
  { value: 'high', key: 'outputs.generate.qualityHigh' },
]

/** Files each file-based renderer accepts (checked again by the API). */
export const ACCEPTED_EXTENSIONS: Record<string, string[]> = {
  analysis: ['.csv', '.tsv', '.txt', '.xlsx'],
  file_edit: ['.docx', '.xlsx', '.pdf'],
}

export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024
