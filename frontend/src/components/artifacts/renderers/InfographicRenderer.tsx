'use client'

import { useState } from 'react'
import { ImageDown } from 'lucide-react'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { Button } from '@/components/ui/button'
import { fileByRole, useArtifactFileUrl } from '@/lib/hooks/use-artifact-file'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { safeFilename, saveBlob } from '@/lib/utils/download'
import { ArtifactImage, FileStatus, Note, SectionHeading } from './shared'
import type { ArtifactRendererProps } from './types'
import { asArray, asString } from './types'

const PNG_SCALE = 2
const FALLBACK_SIZE = { width: 1080, height: 1350 }

/** Width and height of an SVG document, from its attributes or its viewBox. */
function svgSize(text: string): { width: number; height: number } {
  const root = new DOMParser().parseFromString(text, 'image/svg+xml').documentElement
  const length = (name: string) => {
    const raw = root.getAttribute(name) ?? ''
    const value = parseFloat(raw)
    // A relative size ("100%") says nothing about the drawing's own size.
    return !raw.includes('%') && Number.isFinite(value) && value > 0 ? value : undefined
  }
  const box = (root.getAttribute('viewBox') ?? '').split(/[\s,]+/).map(Number)
  const boxWidth = box.length === 4 && box[2] > 0 ? box[2] : undefined
  const boxHeight = box.length === 4 && box[3] > 0 ? box[3] : undefined
  return {
    width: length('width') ?? boxWidth ?? FALLBACK_SIZE.width,
    height: length('height') ?? boxHeight ?? FALLBACK_SIZE.height,
  }
}

/** Draws an SVG onto a canvas at `scale` and returns it as a PNG blob. */
export async function rasterizeSvg(svg: Blob, scale = PNG_SCALE): Promise<Blob> {
  const { width, height } = svgSize(await svg.text())
  const url = URL.createObjectURL(svg)
  try {
    const image = new Image()
    await new Promise<void>((resolve, reject) => {
      image.onload = () => resolve()
      image.onerror = () => reject(new Error('The SVG could not be loaded'))
      image.src = url
    })
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(width * scale)
    canvas.height = Math.round(height * scale)
    const context = canvas.getContext('2d')
    if (!context) throw new Error('No 2D canvas')
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(blob => (blob ? resolve(blob) : reject(new Error('No PNG'))), 'image/png')
    )
  } finally {
    URL.revokeObjectURL(url)
  }
}

/** A generated infographic (SVG), its PNG download, and the sections it was built from. */
export function InfographicRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const { toast } = useToast()
  const [converting, setConverting] = useState(false)
  const data = artifact.data ?? {}
  const title = asString(data.title) || artifact.title
  const svgFile = fileByRole(artifact, 'svg')
  const svg = useArtifactFileUrl(artifact.id, svgFile)
  const keyNumbers = asArray(data.key_numbers)
  const sections = asArray(data.sections)
  const takeaway = asString(data.takeaway)

  const downloadPng = async () => {
    if (!svg.blob) return
    setConverting(true)
    try {
      saveBlob(await rasterizeSvg(svg.blob), `${safeFilename(title, 'infographic')}.png`)
    } catch {
      toast({ title: t('common.error'), description: t('outputs.renderers.downloadPngFailed'), variant: 'destructive' })
    } finally {
      setConverting(false)
    }
  }

  return (
    <div className="space-y-5">
      {svgFile &&
        (svg.url ? (
          <div className="space-y-2">
            {/* eslint-disable-next-line @next/next/no-img-element -- object URL of an authenticated download */}
            <img src={svg.url} alt={title} className="mx-auto h-auto max-w-full rounded-lg border border-border" />
            <div className="flex justify-end">
              <Button type="button" size="sm" variant="outline" onClick={downloadPng} disabled={converting}>
                <ImageDown className="mr-2 size-4" aria-hidden="true" />
                {t('outputs.renderers.downloadPng')}
              </Button>
            </div>
          </div>
        ) : (
          <FileStatus isError={svg.isError} />
        ))}
      <ArtifactImage artifactId={artifact.id} file={fileByRole(artifact, 'illustration')} alt={title} />
      {artifact.meta?.note === 'no_image_model' && <Note>{t('outputs.renderers.noImageModel')}</Note>}

      {keyNumbers.length > 0 && (
        <ul className="grid gap-3 sm:grid-cols-3">
          {keyNumbers.map((item, index) => (
            <li key={index} className="rounded-lg border border-border px-4 py-3">
              <p className="text-2xl font-semibold">{asString(item.value)}</p>
              <p className="text-sm text-muted-foreground">{asString(item.label)}</p>
              <PassageLink passage={item} className="mt-1" />
            </li>
          ))}
        </ul>
      )}

      {sections.length > 0 && (
        <div className="space-y-3">
          <SectionHeading>{t('outputs.renderers.sections')}</SectionHeading>
          <ol className="space-y-3">
            {sections.map((section, index) => (
              <li key={index} className="rounded-lg border border-border px-4 py-3">
                <p className="text-sm font-semibold">{asString(section.heading)}</p>
                {asString(section.text) && <p className="mt-1 text-sm text-muted-foreground">{asString(section.text)}</p>}
                <PassageLink passage={section} className="mt-1" />
              </li>
            ))}
          </ol>
        </div>
      )}

      {takeaway && (
        <div className="rounded-lg border border-border px-4 py-3">
          <SectionHeading>{t('outputs.renderers.takeaway')}</SectionHeading>
          <p className="mt-1 text-sm">{takeaway}</p>
        </div>
      )}
    </div>
  )
}
