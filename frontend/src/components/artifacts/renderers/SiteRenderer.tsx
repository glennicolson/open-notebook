'use client'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { useTranslation } from '@/lib/hooks/use-translation'
import { Note, SectionHeading } from './shared'
import type { ArtifactRendererProps } from './types'
import { asArray, asString } from './types'

/**
 * Sandbox of a generated page: scripts may run, but the page gets an opaque
 * origin (no allow-same-origin: no cookies, storage or API access), cannot open
 * windows, submit forms or navigate the app. Its own CSP meta blocks the network.
 * Never widen this list.
 */
export const SITE_SANDBOX = 'allow-scripts'

/** An interactive single-file page, in a sandboxed frame, with the passages it quotes. */
export function SiteRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const passages = asArray(artifact.meta?.passages)

  return (
    <div className="space-y-4">
      <iframe
        sandbox={SITE_SANDBOX}
        srcDoc={artifact.content ?? ''}
        referrerPolicy="no-referrer"
        title={t('outputs.renderers.siteFrameTitle', { title: artifact.title })}
        className="h-[70vh] w-full rounded-lg border border-border bg-background"
      />
      <Note>{t('outputs.renderers.siteSandboxNote')}</Note>
      {passages.length > 0 && (
        <div className="space-y-2">
          <SectionHeading>{t('outputs.renderers.sourcesQuoted')}</SectionHeading>
          <ul className="space-y-2">
            {passages.map((passage, index) => (
              <li key={index} className="rounded-lg border border-border px-4 py-2">
                {asString(passage.quote) && <blockquote className="text-sm italic">{asString(passage.quote)}</blockquote>}
                <PassageLink passage={passage} className="mt-1" />
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
