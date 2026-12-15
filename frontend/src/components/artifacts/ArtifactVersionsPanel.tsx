'use client'

import { useMemo, useState } from 'react'
import type { TFunction } from 'i18next'
import { format } from 'date-fns'
import { GitCompare, History, Wand2 } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import {
  useArtifactVersion,
  useArtifactVersions,
  useRestoreArtifactVersion,
  useReviseArtifact,
} from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Artifact, ArtifactVersion } from '@/lib/types/artifacts'
import { cn } from '@/lib/utils'
import { getDateLocale } from '@/lib/utils/date-locale'
import { MAX_DIFF_LINES, diffLines } from '@/lib/utils/line-diff'

interface ArtifactVersionsPanelProps {
  artifact: Pick<Artifact, 'id' | 'status' | 'version'>
  /** Called once a revision or a restore was queued (e.g. to show the output). */
  onChanged?: () => void
}

const parseDate = (value: string) => new Date(value.replace(' ', 'T'))

/** What made a version: the change asked for, a restore, or the first run. */
function versionOrigin(version: ArtifactVersion, t: TFunction) {
  if (version.restored_from) return t('outputs.versions.restoredFrom', { number: version.restored_from })
  if (version.revision_instruction) return version.revision_instruction
  if (version.number === 1) return t('outputs.versions.firstVersion')
  return t('outputs.versions.regenerated')
}

/** The line diff of two versions' text. */
function VersionDiff({ artifactId, from, to }: { artifactId: string; from: number; to: number }) {
  const { t } = useTranslation()
  const older = useArtifactVersion(artifactId, from)
  const newer = useArtifactVersion(artifactId, to)
  const before = older.data?.content
  const after = newer.data?.content
  const diff = useMemo(
    () => (older.data && newer.data ? diffLines(before, after) : null),
    [older.data, newer.data, before, after]
  )

  if (older.isPending || newer.isPending) {
    return (
      <div className="flex justify-center py-6" role="status">
        <LoadingSpinner />
      </div>
    )
  }
  if (!diff) return null
  if (!before && !after) {
    return <p className="text-sm text-muted-foreground">{t('outputs.versions.compareNoText')}</p>
  }
  if (diff.added === 0 && diff.removed === 0) {
    return <p className="text-sm text-muted-foreground">{t('outputs.versions.compareIdentical')}</p>
  }

  return (
    <div className="space-y-2">
      <p className="text-xs text-muted-foreground">
        {t('outputs.versions.compareSummary', { added: diff.added, removed: diff.removed })}
        {diff.truncated && <> · {t('outputs.versions.compareTruncated', { count: MAX_DIFF_LINES })}</>}
      </p>
      <ol
        className="max-h-96 overflow-auto rounded-md border border-border font-mono text-xs"
        aria-label={t('outputs.versions.compareTitle')}
        data-testid="version-diff"
      >
        {diff.lines.map((line, index) => (
          <li
            key={index}
            className={cn(
              'flex gap-2 whitespace-pre-wrap break-words px-2 py-0.5',
              line.op === 'add' && 'bg-fern-tint',
              line.op === 'remove' && 'bg-destructive-tint'
            )}
            data-op={line.op}
          >
            <span aria-hidden="true" className="w-3 shrink-0 select-none text-muted-foreground">
              {line.op === 'add' ? '+' : line.op === 'remove' ? '−' : ' '}
            </span>
            {line.op !== 'equal' && (
              <span className="sr-only">
                {line.op === 'add' ? t('outputs.versions.addedLine') : t('outputs.versions.removedLine')}:{' '}
              </span>
            )}
            <span className="min-w-0 flex-1">{line.text || ' '}</span>
          </li>
        ))}
      </ol>
    </div>
  )
}

/** An output's versions: list, revise with an instruction, restore and compare. */
export function ArtifactVersionsPanel({ artifact, onChanged }: ArtifactVersionsPanelProps) {
  const { t, language } = useTranslation()
  const { data: versions, isPending } = useArtifactVersions(artifact.id, artifact.version)
  const revise = useReviseArtifact()
  const restore = useRestoreArtifactVersion()
  const [instruction, setInstruction] = useState('')
  const [restoring, setRestoring] = useState<number | null>(null)
  // Chosen versions to compare; null = the default (the two newest).
  const [fromChoice, setFromChoice] = useState<number | null>(null)
  const [toChoice, setToChoice] = useState<number | null>(null)
  const [comparing, setComparing] = useState<{ from: number; to: number } | null>(null)
  const busy = artifact.status === 'queued' || artifact.status === 'running'

  const list = versions ?? []
  const from = fromChoice ?? list[1]?.number ?? null
  const to = toChoice ?? list[0]?.number ?? null

  const submitRevision = () => {
    const text = instruction.trim()
    if (!text) return
    revise.mutate(
      { id: artifact.id, instruction: text },
      {
        onSuccess: () => {
          setInstruction('')
          onChanged?.()
        },
      }
    )
  }

  return (
    <div className="space-y-6">
      <section className="space-y-2">
        <Label htmlFor="artifact-revise">
          {t('outputs.versions.reviseLabel')}
        </Label>
        <Textarea
          id="artifact-revise"
          rows={3}
          maxLength={4000}
          value={instruction}
          onChange={event => setInstruction(event.target.value)}
          placeholder={t('outputs.versions.revisePlaceholder')}
          disabled={busy}
        />
        <div className="flex items-start justify-between gap-3">
          <p className="text-xs text-muted-foreground">
            {busy ? t('outputs.versions.busy') : t('outputs.versions.reviseHint')}
          </p>
          <Button size="sm" onClick={submitRevision} disabled={busy || !instruction.trim() || revise.isPending}>
            <Wand2 className="mr-2 size-4" />
            {t('outputs.versions.revise')}
          </Button>
        </div>
      </section>

      <section className="space-y-2" aria-labelledby="artifact-versions-title">
        <h3 id="artifact-versions-title" className="flex items-center gap-2 text-sm font-medium">
          <History className="size-4" aria-hidden="true" />
          {t('outputs.versions.title')}
        </h3>
        {isPending ? (
          <div className="flex justify-center py-6" role="status">
            <LoadingSpinner />
          </div>
        ) : list.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('outputs.versions.empty')}</p>
        ) : (
          <ul className="divide-y divide-border rounded-md border border-border">
            {list.map(version => (
              <li key={version.number} className="flex items-start justify-between gap-3 px-3 py-2.5">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
                    {t('outputs.versions.versionNumber', { number: version.number })}
                    {version.current && <Badge variant="secondary">{t('outputs.versions.current')}</Badge>}
                    <span className="text-xs font-normal text-muted-foreground">
                      {format(parseDate(version.created), 'PPp', { locale: getDateLocale(language) })}
                    </span>
                  </div>
                  <p className="break-words text-xs text-muted-foreground">{versionOrigin(version, t)}</p>
                </div>
                {!version.current && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="shrink-0"
                    disabled={busy || restore.isPending}
                    onClick={() => setRestoring(version.number)}
                    aria-label={`${t('outputs.versions.restore')}: ${t('outputs.versions.versionNumber', { number: version.number })}`}
                  >
                    {t('outputs.versions.restore')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {list.length >= 2 && from !== null && to !== null && (
        <section className="space-y-3" aria-labelledby="artifact-compare-title">
          <h3 id="artifact-compare-title" className="flex items-center gap-2 text-sm font-medium">
            <GitCompare className="size-4" aria-hidden="true" />
            {t('outputs.versions.compareTitle')}
          </h3>
          <div className="flex flex-wrap items-end gap-3">
            {(
              [
                ['artifact-compare-from', 'outputs.versions.compareFrom', from, setFromChoice],
                ['artifact-compare-to', 'outputs.versions.compareTo', to, setToChoice],
              ] as const
            ).map(([id, labelKey, value, setValue]) => (
              <div key={id} className="space-y-1">
                <Label htmlFor={id} className="text-xs">
                  {t(labelKey)}
                </Label>
                <Select value={String(value)} onValueChange={next => setValue(Number(next))}>
                  <SelectTrigger id={id} size="sm" className="min-w-36">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {list.map(version => (
                      <SelectItem key={version.number} value={String(version.number)}>
                        {t('outputs.versions.versionNumber', { number: version.number })}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ))}
            <Button variant="outline" size="sm" disabled={from === to} onClick={() => setComparing({ from, to })}>
              {t('outputs.versions.compare')}
            </Button>
          </div>
          {from === to && <p className="text-xs text-muted-foreground">{t('outputs.versions.compareSame')}</p>}
          {comparing && <VersionDiff artifactId={artifact.id} from={comparing.from} to={comparing.to} />}
        </section>
      )}

      <ConfirmDialog
        open={restoring !== null}
        onOpenChange={open => !open && setRestoring(null)}
        title={t('outputs.versions.restoreTitle', { number: restoring ?? 0 })}
        description={t('outputs.versions.restoreDesc', { number: restoring ?? 0 })}
        confirmText={t('outputs.versions.restore')}
        isLoading={restore.isPending}
        onConfirm={() => {
          if (restoring === null) return
          restore.mutate(
            { id: artifact.id, number: restoring },
            {
              onSuccess: () => {
                setRestoring(null)
                onChanged?.()
              },
            }
          )
        }}
      />
    </div>
  )
}
