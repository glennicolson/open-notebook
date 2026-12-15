'use client'

import { useState } from 'react'
import Link from 'next/link'
import { formatDistanceToNow } from 'date-fns'
import { ChevronDown, Loader2, Settings2, Sparkles } from 'lucide-react'

import { ARTIFACT_STATUS_KEYS } from '@/components/artifacts/artifact-labels'
import { progressLabel } from '@/components/artifacts/artifact-progress'
import { ArtifactViewerDialog } from '@/components/artifacts/ArtifactViewerDialog'
import { GenerateArtifactDialog } from '@/components/artifacts/GenerateArtifactDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useArtifactTypes, useArtifacts } from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { ArtifactType } from '@/lib/types/artifacts'
import { getDateLocale } from '@/lib/utils/date-locale'

interface StudioColumnProps {
  notebookId: string
  sources: Array<{ id: string; title: string | null }>
}

/** The notebook's Studio: generate artifacts from its sources and open the ones made so far. */
export function StudioColumn({ notebookId, sources }: StudioColumnProps) {
  const { t, language } = useTranslation()
  const { data: types = [] } = useArtifactTypes()
  const { data: artifacts, isLoading } = useArtifacts(notebookId)
  const [generating, setGenerating] = useState<ArtifactType | null>(null)
  const [openId, setOpenId] = useState<string | null>(null)

  return (
    <Card className="flex h-full flex-col overflow-hidden">
      <CardHeader className="flex-shrink-0 pb-3">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="text-lg">{t('artifacts.studio')}</CardTitle>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm">
                <Sparkles className="mr-2 size-4" />
                {t('artifacts.generate')}
                <ChevronDown className="ml-2 size-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-h-96 w-72 overflow-y-auto">
              {types.map(type => (
                <DropdownMenuItem key={type.id} onClick={() => setGenerating(type)} className="flex-col items-start gap-0.5">
                  <span className="font-medium">{type.title}</span>
                  {type.description && <span className="text-xs text-muted-foreground">{type.description}</span>}
                </DropdownMenuItem>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuItem asChild>
                <Link href="/artifact-types">
                  <Settings2 className="mr-2 size-4" />
                  {t('artifacts.manageTypes')}
                </Link>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </CardHeader>

      <CardContent className="min-h-0 flex-1 overflow-y-auto">
        {isLoading ? (
          <div className="flex justify-center py-8">
            <LoadingSpinner />
          </div>
        ) : !artifacts || artifacts.length === 0 ? (
          <EmptyState icon={Sparkles} title={t('artifacts.emptyTitle')} description={t('artifacts.emptyDesc')} />
        ) : (
          <ul className="space-y-2">
            {artifacts.map(artifact => {
              const busy = artifact.status === 'queued' || artifact.status === 'running'
              const progress = busy ? progressLabel(artifact.progress, t) : null
              return (
                <li key={artifact.id}>
                  <button
                    type="button"
                    onClick={() => setOpenId(artifact.id)}
                    className="w-full rounded-lg border border-border bg-card px-3 py-2.5 text-left transition-colors hover:bg-accent/50"
                  >
                    <span className="flex items-start justify-between gap-2">
                      <span className="min-w-0 truncate text-sm font-medium">{artifact.title}</span>
                      {artifact.status !== 'completed' && (
                        <Badge variant={artifact.status === 'failed' ? 'destructive' : 'outline'} className="shrink-0 gap-1">
                          {busy && <Loader2 className="size-3 animate-spin" aria-hidden="true" />}
                          {t(ARTIFACT_STATUS_KEYS[artifact.status])}
                        </Badge>
                      )}
                    </span>
                    <span className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                      <span>{artifact.type_title}</span>
                      <span aria-hidden="true">·</span>
                      <span>
                        {formatDistanceToNow(new Date(artifact.created.replace(' ', 'T')), {
                          addSuffix: true,
                          locale: getDateLocale(language),
                        })}
                      </span>
                    </span>
                    {progress && (
                      <span className="mt-1 block text-xs text-muted-foreground" data-testid="artifact-progress">
                        {progress}
                      </span>
                    )}
                  </button>
                </li>
              )
            })}
          </ul>
        )}
      </CardContent>

      <GenerateArtifactDialog
        type={generating}
        notebookId={notebookId}
        sources={sources}
        onClose={() => setGenerating(null)}
      />
      <ArtifactViewerDialog artifactId={openId} onClose={() => setOpenId(null)} />
    </Card>
  )
}
