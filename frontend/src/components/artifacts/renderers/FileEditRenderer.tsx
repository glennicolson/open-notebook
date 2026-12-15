'use client'

import { useState } from 'react'
import { Download } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { artifactsApi } from '@/lib/api/artifacts'
import { fileByRole } from '@/lib/hooks/use-artifact-file'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { saveBlobResponse } from '@/lib/utils/download'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { Note, SectionHeading } from './shared'
import type { ArtifactRendererProps } from './types'
import { asArray, asString } from './types'

// Literal keys: the unused-key test looks for each one in the source.
const STATUS_KEYS: Record<string, string> = {
  applied: 'outputs.renderers.statusApplied',
  skipped: 'outputs.renderers.statusSkipped',
}

/** An edit of an uploaded Word, Excel or PDF file: what changed, and the new file. */
export function FileEditRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const { toast } = useToast()
  const [downloading, setDownloading] = useState(false)
  const data = artifact.data ?? {}
  const kind = asString(data.kind)
  const inputName = asString(data.input_name)
  const instruction = asString(data.instruction)
  const summary = asString(data.summary)
  const changes = asArray(data.changes)
  const output = fileByRole(artifact, 'output')

  const download = async () => {
    setDownloading(true)
    try {
      const response = await artifactsApi.export(artifact.id, 'original')
      saveBlobResponse(response, output?.name || inputName || 'edited-file')
    } catch (error) {
      toast({ title: t('common.error'), description: getApiErrorMessage(error, key => t(key)), variant: 'destructive' })
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-border bg-muted px-4 py-3">
        <div className="min-w-0 space-y-1">
          {inputName && (
            <p className="truncate text-sm font-medium">{t('outputs.renderers.fileEditInput', { name: inputName })}</p>
          )}
          {instruction && <p className="text-sm text-muted-foreground">{instruction}</p>}
        </div>
        <Button type="button" onClick={download} disabled={downloading}>
          <Download className="mr-2 size-4" aria-hidden="true" />
          {t('outputs.renderers.downloadEdited')}
        </Button>
      </div>

      {summary && <p className="text-sm">{summary}</p>}
      <Note>{t('outputs.renderers.originalUnchanged')}</Note>
      {kind === 'xlsx' && <Note>{t('outputs.renderers.xlsxChartsNote')}</Note>}

      <div className="space-y-2">
        <SectionHeading>{t('outputs.renderers.changes')}</SectionHeading>
        {changes.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('outputs.renderers.noChanges')}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full border-collapse border border-border text-sm">
              <thead className="bg-muted">
                <tr>
                  {[
                    t('outputs.renderers.changeWhere'),
                    t('outputs.renderers.changeBefore'),
                    t('outputs.renderers.changeAfter'),
                    t('outputs.renderers.changeStatus'),
                  ].map(label => (
                    <th key={label} scope="col" className="border border-border px-3 py-2 text-left font-semibold">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {changes.map((change, index) => {
                  const status = asString(change.status)
                  const reason = asString(change.reason)
                  return (
                    <tr key={index} data-status={status} className="border-b border-border">
                      <th scope="row" className="border border-border px-3 py-2 text-left align-top font-medium">
                        {asString(change.where)}
                      </th>
                      <td className="whitespace-pre-wrap border border-border px-3 py-2 align-top text-muted-foreground">
                        {asString(change.before)}
                      </td>
                      <td className="whitespace-pre-wrap border border-border px-3 py-2 align-top">{asString(change.after)}</td>
                      <td className="border border-border px-3 py-2 align-top">
                        <span className={status === 'applied' ? 'text-fern' : 'text-muted-foreground'}>
                          {STATUS_KEYS[status] ? t(STATUS_KEYS[status]) : status}
                        </span>
                        {reason && <p className="mt-1 text-xs text-muted-foreground">{reason}</p>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
