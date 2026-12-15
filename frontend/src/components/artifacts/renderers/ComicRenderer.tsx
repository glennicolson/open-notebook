'use client'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { fileByRole } from '@/lib/hooks/use-artifact-file'
import { useTranslation } from '@/lib/hooks/use-translation'
import { ArtifactImage, Note, SectionHeading } from './shared'
import type { ArtifactRendererProps } from './types'
import { asArray, asNumber, asString } from './types'

/** A comic: the composed page image, then the panel script it was drawn from. */
export function ComicRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const data = artifact.data ?? {}
  const title = asString(data.title) || artifact.title
  const characters = asArray(data.characters)
  const panels = asArray(data.panels)
  const failedPanels = asNumber(artifact.meta?.failed_panels) ?? 0

  return (
    <div className="space-y-5">
      <ArtifactImage artifactId={artifact.id} file={fileByRole(artifact, 'page')} alt={title} />
      {failedPanels > 0 && <Note>{t('outputs.renderers.failedPanels', { number: failedPanels })}</Note>}
      {asString(data.style) && (
        <p className="text-xs text-muted-foreground">
          {t('outputs.renderers.comicStyle', { style: asString(data.style) })}
        </p>
      )}

      {characters.length > 0 && (
        <div className="space-y-2">
          <SectionHeading>{t('outputs.renderers.characters')}</SectionHeading>
          <ul className="grid gap-2 sm:grid-cols-2">
            {characters.map((character, index) => (
              <li key={index} className="rounded-lg border border-border px-3 py-2 text-sm">
                <span className="font-medium">{asString(character.name)}</span>
                {asString(character.description) && (
                  <span className="text-muted-foreground"> · {asString(character.description)}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {panels.length > 0 && (
        <div className="space-y-2">
          <SectionHeading>{t('outputs.renderers.panelScript')}</SectionHeading>
          <ol className="space-y-3">
            {panels.map((panel, index) => {
              const dialogue = asArray(panel.dialogue)
              return (
                <li key={index} className="rounded-lg border border-border px-4 py-3">
                  <p className="font-mono text-xs text-muted-foreground">
                    {t('outputs.renderers.panelNumber', { number: index + 1 })}
                  </p>
                  {asString(panel.scene) && <p className="mt-1 text-sm text-muted-foreground">{asString(panel.scene)}</p>}
                  {asString(panel.caption) && <p className="mt-1 text-sm italic">{asString(panel.caption)}</p>}
                  {dialogue.length > 0 && (
                    <ul className="mt-2 space-y-1">
                      {dialogue.map((line, position) => (
                        <li key={position} className="text-sm">
                          <span className="font-semibold">{asString(line.speaker)}:</span> {asString(line.text)}
                        </li>
                      ))}
                    </ul>
                  )}
                  <PassageLink passage={panel} className="mt-1" />
                </li>
              )
            })}
          </ol>
        </div>
      )}
    </div>
  )
}
