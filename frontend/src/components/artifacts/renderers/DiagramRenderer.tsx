'use client'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { fileByRole } from '@/lib/hooks/use-artifact-file'
import { useTranslation } from '@/lib/hooks/use-translation'
import { ArtifactImage, Note, SectionHeading } from './shared'
import type { ArtifactRendererProps } from './types'
import { asArray, asString } from './types'

/**
 * An Excalidraw diagram. The SVG drawn with it is the in-app view (the
 * Excalidraw editor package is too heavy to embed); the .excalidraw scene is in
 * the export menu for editing elsewhere.
 */
export function DiagramRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const data = artifact.data ?? {}
  const title = asString(data.title) || artifact.title
  const nodes = asArray(data.nodes)
  const labels = new Map(nodes.map(node => [asString(node.id), asString(node.label) || asString(node.id)]))
  const edges = asArray(data.edges)

  return (
    <div className="space-y-4">
      <ArtifactImage artifactId={artifact.id} file={fileByRole(artifact, 'svg')} alt={title} className="bg-background" />
      {fileByRole(artifact, 'scene') && <Note>{t('outputs.renderers.excalidrawHint')}</Note>}

      {nodes.length > 0 && (
        <div className="space-y-2">
          <SectionHeading>{t('outputs.renderers.diagramNodes')}</SectionHeading>
          <ul className="grid gap-2 sm:grid-cols-2">
            {nodes.map((node, index) => (
              <li key={index} className="rounded-lg border border-border px-3 py-2">
                <p className="text-sm font-medium">{asString(node.label) || asString(node.id)}</p>
                {asString(node.kind) && <p className="text-xs text-muted-foreground">{asString(node.kind)}</p>}
                <PassageLink passage={node} className="mt-1" />
              </li>
            ))}
          </ul>
        </div>
      )}

      {edges.length > 0 && (
        <div className="space-y-2">
          <SectionHeading>{t('outputs.renderers.diagramLinks')}</SectionHeading>
          <ul className="space-y-1 text-sm">
            {edges.map((edge, index) => {
              const from = labels.get(asString(edge.from)) ?? asString(edge.from)
              const to = labels.get(asString(edge.to)) ?? asString(edge.to)
              return (
                <li key={index}>
                  {from} → {to}
                  {asString(edge.label) && <span className="text-muted-foreground"> ({asString(edge.label)})</span>}
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}
