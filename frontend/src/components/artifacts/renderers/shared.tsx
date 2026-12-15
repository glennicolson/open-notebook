'use client'

import type { ReactNode } from 'react'
import { Info } from 'lucide-react'

import { useArtifactFileUrl } from '@/lib/hooks/use-artifact-file'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { ArtifactFile } from '@/lib/types/artifacts'
import { cn } from '@/lib/utils'

/** Placeholder shown while a produced file downloads, or when it could not. */
export function FileStatus({ isError, className }: { isError: boolean; className?: string }) {
  const { t } = useTranslation()
  return (
    <div
      role={isError ? 'alert' : 'status'}
      className={cn(
        'flex min-h-32 items-center justify-center rounded-lg border border-dashed border-border px-4 py-6 text-sm text-muted-foreground',
        className
      )}
    >
      {isError ? t('outputs.renderers.fileMissing') : t('outputs.renderers.loadingFile')}
    </div>
  )
}

/**
 * A produced image (PNG, or SVG, which cannot run scripts inside an <img>),
 * fetched with the auth header and shown from an object URL.
 */
export function ArtifactImage({
  artifactId,
  file,
  alt,
  className,
}: {
  artifactId: string
  file: ArtifactFile | null
  alt: string
  className?: string
}) {
  const { url, isError } = useArtifactFileUrl(artifactId, file)
  if (!file) return null
  if (!url) return <FileStatus isError={isError} />
  return (
    // eslint-disable-next-line @next/next/no-img-element -- object URL of an authenticated download
    <img src={url} alt={alt} className={cn('mx-auto h-auto max-w-full rounded-lg border border-border', className)} />
  )
}

/** A small muted remark about the output (a fallback taken, a limit). */
export function Note({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cn('flex items-start gap-2 rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground', className)}>
      <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  )
}

/** Section heading inside a renderer. */
export function SectionHeading({ children }: { children: ReactNode }) {
  return <h3 className="text-sm font-semibold">{children}</h3>
}

/** A collapsible block (native <details>, keyboard and screen-reader friendly). */
export function Disclosure({ summary, children, className }: { summary: ReactNode; children: ReactNode; className?: string }) {
  return (
    <details className={cn('group rounded-md border border-border', className)}>
      <summary className="cursor-pointer select-none px-3 py-2 text-sm font-medium">{summary}</summary>
      <div className="border-t border-border px-3 py-2">{children}</div>
    </details>
  )
}

/** Bordered data table; the first cell of each row is its row header. */
export function DataTable({ columns, rows }: { columns: string[]; rows: string[][] }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full border-collapse border border-border text-sm">
        {columns.length > 0 && (
          <thead className="bg-muted">
            <tr>
              {columns.map((column, index) => (
                <th key={index} scope="col" className="border border-border px-3 py-2 text-left font-semibold">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
        )}
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className="border-b border-border">
              {row.map((cell, position) =>
                position === 0 ? (
                  <th key={position} scope="row" className="border border-border px-3 py-2 text-left font-medium">
                    {cell}
                  </th>
                ) : (
                  <td key={position} className="border border-border px-3 py-2 align-top">
                    {cell}
                  </td>
                )
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
