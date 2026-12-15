'use client'

import { AlertCircle } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { filesByRole } from '@/lib/hooks/use-artifact-file'
import { useTranslation } from '@/lib/hooks/use-translation'
import { ArtifactImage, DataTable, Disclosure, SectionHeading } from './shared'
import type { ArtifactRendererProps } from './types'
import { asArray, asNumber, asString } from './types'

/** Longest run of backticks in `text`, so a fence around it can be longer. */
const fenceFor = (text: string) => '`'.repeat(Math.max(3, ...(text.match(/`+/g) ?? []).map(run => run.length + 1)))

/** A data analysis run in the sandbox: answer, charts, result table, and the code behind it. */
export function AnalysisRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const data = artifact.data ?? {}
  const question = asString(data.question)
  const explanation = asString(data.explanation)
  const approach = asString(data.approach)
  const code = asString(data.code)
  const stdout = asString(data.stdout)
  const error = asString(data.error)
  const attempts = asNumber(data.attempts)
  const inputName = asString(data.input_name)
  const table = (data.table ?? null) as Record<string, unknown> | null
  const columns = asArray<unknown>(table?.columns).map(column => asString(column))
  const rows = asArray<unknown>(table?.rows).map(row => asArray<unknown>(row).map(cell => asString(cell)))
  const charts = filesByRole(artifact, 'chart')
  const fence = fenceFor(code)

  return (
    <div className="space-y-5">
      <div className="space-y-1">
        {question && <p className="text-base font-semibold">{question}</p>}
        {inputName && (
          <p className="text-xs text-muted-foreground">{t('outputs.renderers.analysisInput', { name: inputName })}</p>
        )}
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertCircle className="size-4" aria-hidden="true" />
          <AlertTitle>{t('outputs.renderers.analysisFailed')}</AlertTitle>
          <AlertDescription>
            <pre className="whitespace-pre-wrap break-words font-mono text-xs">{error}</pre>
          </AlertDescription>
        </Alert>
      )}

      {explanation && <MarkdownRenderer>{explanation}</MarkdownRenderer>}

      {charts.map((chart, index) => (
        <ArtifactImage
          key={chart.name}
          artifactId={artifact.id}
          file={chart}
          alt={t('outputs.renderers.chartAlt', { number: index + 1 })}
          className="bg-background"
        />
      ))}

      {(columns.length > 0 || rows.length > 0) && (
        <div className="space-y-2">
          <SectionHeading>{t('outputs.renderers.analysisResult')}</SectionHeading>
          <DataTable columns={columns} rows={rows} />
        </div>
      )}

      {approach && (
        <div className="space-y-1">
          <SectionHeading>{t('outputs.renderers.analysisApproach')}</SectionHeading>
          <p className="text-sm text-muted-foreground">{approach}</p>
        </div>
      )}

      {code && (
        <Disclosure summary={t('outputs.renderers.analysisCode')}>
          <MarkdownRenderer>{`${fence}python\n${code}\n${fence}`}</MarkdownRenderer>
        </Disclosure>
      )}
      {stdout && (
        <Disclosure summary={t('outputs.renderers.analysisOutput')}>
          <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">{stdout}</pre>
        </Disclosure>
      )}
      {attempts !== undefined && attempts > 1 && (
        <p className="text-xs text-muted-foreground">{t('outputs.renderers.analysisAttempts', { number: attempts })}</p>
      )}
    </div>
  )
}
