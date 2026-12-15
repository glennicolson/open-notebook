'use client'

import { useState } from 'react'
import { CommentsButton } from '@/components/comments/CommentsButton'
import { AlertCircle, Download, History, Link2, RefreshCw, Trash2 } from 'lucide-react'

import { ARTIFACT_EXPORT_KEYS, ARTIFACT_STATUS_KEYS } from '@/components/artifacts/artifact-labels'
import { progressLabel } from '@/components/artifacts/artifact-progress'
import { ArtifactVersionsPanel } from '@/components/artifacts/ArtifactVersionsPanel'
import { ArtifactView } from '@/components/artifacts/renderers/registry'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useArtifact, useDeleteArtifact, useExportArtifact, useRegenerateArtifact } from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { ShareDialog } from '@/components/accounts/ShareDialog'

interface ArtifactViewerDialogProps {
  artifactId: string | null
  onClose: () => void
}

/** Shows one artifact with its renderer, and the actions on it: export, regenerate, delete. */
export function ArtifactViewerDialog({ artifactId, onClose }: ArtifactViewerDialogProps) {
  const { t } = useTranslation()
  const { data: artifact, isPending } = useArtifact(artifactId)
  const regenerate = useRegenerateArtifact()
  const remove = useDeleteArtifact()
  const exportArtifact = useExportArtifact()
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [view, setView] = useState<'output' | 'versions'>('output')
  const [sharing, setSharing] = useState(false)
  const { multiUser } = useAccountRole()
  const busy = artifact?.status === 'queued' || artifact?.status === 'running'
  const progress = busy ? progressLabel(artifact?.progress, t) : null
  const close = () => {
    setView('output')
    onClose()
  }

  return (
    <>
      <Dialog open={!!artifactId} onOpenChange={open => !open && close()}>
        <DialogContent className="flex max-h-[90vh] max-w-4xl flex-col">
          <DialogHeader>
            <DialogTitle className="pr-8">{artifact?.title ?? t('common.loading')}</DialogTitle>
            <DialogDescription asChild>
              <div className="flex flex-wrap items-center gap-2">
                {artifact && (
                  <>
                    <Badge variant="secondary">{artifact.type_title}</Badge>
                    <Badge variant={artifact.status === 'failed' ? 'destructive' : 'outline'}>
                      {t(ARTIFACT_STATUS_KEYS[artifact.status])}
                    </Badge>
                    <span className="text-xs">{t('artifacts.fromSources', { count: artifact.source_ids.length })}</span>
                    {!!artifact.version && artifact.version > 0 && (
                      <span className="text-xs">{t('outputs.versions.versionNumber', { number: artifact.version })}</span>
                    )}
                  </>
                )}
              </div>
            </DialogDescription>
          </DialogHeader>

          {artifact && (
            <Tabs value={view} onValueChange={value => setView(value as 'output' | 'versions')}>
              <TabsList>
                <TabsTrigger value="output">{t('outputs.versions.output')}</TabsTrigger>
                <TabsTrigger value="versions">
                  <History className="mr-1.5 size-4" aria-hidden="true" />
                  {t('outputs.versions.title')}
                </TabsTrigger>
              </TabsList>
            </Tabs>
          )}

          <div className="min-h-0 flex-1 overflow-y-auto py-2">
            {artifact && view === 'versions' ? (
              <ArtifactVersionsPanel artifact={artifact} onChanged={() => setView('output')} />
            ) : (
              <>
                {(isPending || busy) && (
                  <div className="flex flex-col items-center gap-3 py-12 text-sm text-muted-foreground" role="status">
                    <LoadingSpinner size="lg" />
                    {busy && t('artifacts.generating')}
                    {progress && <span data-testid="artifact-progress">{progress}</span>}
                  </div>
                )}
                {artifact?.status === 'failed' && (
                  <Alert variant="destructive">
                    <AlertCircle className="size-4" />
                    <AlertTitle>{t('artifacts.failedTitle')}</AlertTitle>
                    <AlertDescription className="break-words">{artifact.error_message}</AlertDescription>
                  </Alert>
                )}
                {artifact?.status === 'completed' && <ArtifactView artifact={artifact} />}
              </>
            )}
          </div>

          {artifact && (
            <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
              {artifact.export_formats.length > 0 && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="outline" size="sm" disabled={exportArtifact.isPending}>
                      <Download className="mr-2 size-4" />
                      {t('artifacts.export')}
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    {artifact.export_formats.map(format => (
                      <DropdownMenuItem key={format} onClick={() => exportArtifact.mutate({ artifact, format })}>
                        {t(ARTIFACT_EXPORT_KEYS[format])}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
              <CommentsButton
                notebookId={artifact.notebook_id}
                target={{ kind: 'artifact', id: artifact.id }}
              />
              {multiUser && artifact.status === 'completed' && (
                <Button variant="outline" size="sm" onClick={() => setSharing(true)}>
                  <Link2 className="mr-2 size-4" />
                  {t('accounts.shareLink')}
                </Button>
              )}
              <Button
                variant="outline"
                size="sm"
                disabled={busy || regenerate.isPending}
                onClick={() => regenerate.mutate(artifact.id)}
              >
                <RefreshCw className="mr-2 size-4" />
                {t('artifacts.regenerate')}
              </Button>
              <Button variant="outline" size="sm" onClick={() => setConfirmDelete(true)}>
                <Trash2 className="mr-2 size-4" />
                {t('common.delete')}
              </Button>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {artifact && sharing && (
        <ShareDialog
          notebookId={artifact.notebook_id}
          open={sharing}
          onOpenChange={setSharing}
          initialTab="links"
          initialKind="artifact"
          initialTarget={artifact.id}
        />
      )}

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={t('artifacts.deleteTitle')}
        description={t('artifacts.deleteDesc')}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => {
          if (!artifact) return
          remove.mutate(artifact, {
            onSuccess: () => {
              setConfirmDelete(false)
              close()
            },
          })
        }}
      />
    </>
  )
}
