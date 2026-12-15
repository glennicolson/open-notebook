'use client'

import { useState } from 'react'
import { Pencil, Plus, RotateCcw, Shapes, Trash2 } from 'lucide-react'

import { ARTIFACT_FORMAT_KEYS, ARTIFACT_RENDERER_KEYS } from '@/components/artifacts/artifact-labels'
import { ArtifactTypeEditorDialog } from '@/components/artifacts/ArtifactTypeEditorDialog'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { EmptyState } from '@/components/common/EmptyState'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AppShell } from '@/components/layout/AppShell'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { useArtifactTypes, useDeleteArtifactType, useRestoreArtifactTypes } from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import type { ArtifactType } from '@/lib/types/artifacts'
import { SharingControls } from '@/components/collab/library/SharingControls'
import { canChangeItem } from '@/lib/types/shared-library'

export default function ArtifactTypesPage() {
  const { t } = useTranslation()
  const { data: types, isLoading } = useArtifactTypes()
  const remove = useDeleteArtifactType()
  const restore = useRestoreArtifactTypes()
  const { canManageInstance, canWrite } = useAccountRole()
  const [editorOpen, setEditorOpen] = useState(false)
  const [editing, setEditing] = useState<ArtifactType | undefined>()
  const [deleting, setDeleting] = useState<ArtifactType | null>(null)

  const openEditor = (artifactType?: ArtifactType) => {
    setEditing(artifactType)
    setEditorOpen(true)
  }

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="space-y-6 p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h1 className="font-display text-2xl font-bold tracking-tight">{t('artifacts.typesTitle')}</h1>
            <div className="flex items-center gap-2">
              {canManageInstance && (
                <Button variant="outline" size="sm" onClick={() => restore.mutate()} disabled={restore.isPending}>
                  <RotateCcw className="mr-2 size-4" />
                  {t('artifacts.restoreDefaults')}
                </Button>
              )}
              {canWrite && (
                <Button size="sm" onClick={() => openEditor()}>
                  <Plus className="mr-2 size-4" />
                  {t('artifacts.newType')}
                </Button>
              )}
            </div>
          </div>
          <p className="max-w-3xl text-muted-foreground">{t('artifacts.typesDesc')}</p>

          {isLoading ? (
            <div className="flex justify-center py-12">
              <LoadingSpinner size="lg" />
            </div>
          ) : !types || types.length === 0 ? (
            <EmptyState icon={Shapes} title={t('artifacts.noTypesTitle')} description={t('artifacts.noTypesDesc')} />
          ) : (
            <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {types.map(artifactType => (
                <li key={artifactType.id}>
                  <Card className="h-full">
                    <CardHeader className="pb-3">
                      <div className="flex items-start justify-between gap-2">
                        <CardTitle className="text-base">{artifactType.title}</CardTitle>
                        {canChangeItem(artifactType) && (
                        <div className="flex shrink-0 gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={t('artifacts.editTypeNamed', { name: artifactType.title })}
                            onClick={() => openEditor(artifactType)}
                          >
                            <Pencil className="size-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={t('artifacts.deleteTypeNamed', { name: artifactType.title })}
                            onClick={() => setDeleting(artifactType)}
                          >
                            <Trash2 className="size-4" />
                          </Button>
                        </div>
                        )}
                      </div>
                      <CardDescription>{artifactType.description}</CardDescription>
                    </CardHeader>
                    <CardContent className="flex flex-wrap gap-2">
                      <Badge variant="outline" className="font-mono">
                        {artifactType.name}
                      </Badge>
                      <Badge variant="secondary">{t(ARTIFACT_FORMAT_KEYS[artifactType.output_format])}</Badge>
                      <Badge variant="secondary">
                        {ARTIFACT_RENDERER_KEYS[artifactType.renderer]
                          ? t(ARTIFACT_RENDERER_KEYS[artifactType.renderer])
                          : artifactType.renderer}
                      </Badge>
                      {artifactType.builtin && <Badge>{t('artifacts.builtin')}</Badge>}
                      <SharingControls
                        kind="artifact-types"
                        item={artifactType}
                        name={artifactType.title}
                        className="w-full"
                      />
                    </CardContent>
                  </Card>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <ArtifactTypeEditorDialog open={editorOpen} onOpenChange={setEditorOpen} artifactType={editing} />
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={open => !open && setDeleting(null)}
        title={t('artifacts.deleteTypeTitle')}
        description={t('artifacts.deleteTypeDesc')}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })}
      />
    </AppShell>
  )
}
