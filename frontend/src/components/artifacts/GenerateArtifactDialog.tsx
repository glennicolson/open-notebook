'use client'

import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useGenerateArtifact } from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Artifact, ArtifactType } from '@/lib/types/artifacts'

interface GenerateArtifactDialogProps {
  /** The type to generate; the dialog is open while this is set. */
  type: ArtifactType | null
  notebookId: string
  sources: Array<{ id: string; title: string | null }>
  onClose: () => void
  onQueued?: (artifact: Artifact) => void
}

/** Pick the sources and add a request, then queue the artifact. */
export function GenerateArtifactDialog({ type, notebookId, sources, onClose, onQueued }: GenerateArtifactDialogProps) {
  const { t } = useTranslation()
  const generate = useGenerateArtifact()
  // Sources the user switched off; everything else is included.
  const [excluded, setExcluded] = useState<Set<string>>(new Set())
  const [instructions, setInstructions] = useState('')
  const selected = sources.filter(source => !excluded.has(source.id))

  const close = () => {
    setExcluded(new Set())
    setInstructions('')
    onClose()
  }
  const toggle = (id: string, include: boolean) =>
    setExcluded(previous => {
      const next = new Set(previous)
      if (include) next.delete(id)
      else next.add(id)
      return next
    })
  const submit = () => {
    if (!type) return
    generate.mutate(
      {
        notebook_id: notebookId,
        type_id: type.id,
        source_ids: selected.map(source => source.id),
        instructions: instructions.trim() || undefined,
      },
      {
        onSuccess: artifact => {
          onQueued?.(artifact)
          close()
        },
      }
    )
  }

  return (
    <Dialog open={!!type} onOpenChange={open => !open && close()}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{t('artifacts.generateTitle', { type: type?.title ?? '' })}</DialogTitle>
          <DialogDescription>{type?.description}</DialogDescription>
        </DialogHeader>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">
            {t('artifacts.sourcesToUse', { selected: selected.length, total: sources.length })}
          </legend>
          {sources.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('artifacts.noSources')}</p>
          ) : (
            <ul className="max-h-48 space-y-2 overflow-y-auto rounded-md border border-border p-3">
              {sources.map(source => (
                <li key={source.id}>
                  <label className="flex cursor-pointer items-center gap-2 text-sm">
                    <Checkbox
                      checked={!excluded.has(source.id)}
                      onCheckedChange={checked => toggle(source.id, checked === true)}
                    />
                    <span className="truncate">{source.title || t('artifacts.untitledSource')}</span>
                  </label>
                </li>
              ))}
            </ul>
          )}
        </fieldset>

        <div className="space-y-2">
          <Label htmlFor="artifact-instructions">{t('artifacts.instructionsLabel')}</Label>
          <Textarea
            id="artifact-instructions"
            rows={3}
            maxLength={4000}
            value={instructions}
            onChange={event => setInstructions(event.target.value)}
            placeholder={t('artifacts.instructionsPlaceholder')}
          />
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={close}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={selected.length === 0 || generate.isPending}>
            {t('artifacts.generate')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
