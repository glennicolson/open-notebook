'use client'

import { useId, useMemo, useState } from 'react'
import { Loader2 } from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Checkbox } from '@/components/ui/checkbox'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import { useMergeNotebook } from '@/lib/hooks/use-portability'
import { useTranslation } from '@/lib/hooks/use-translation'

interface MergeNotebookDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The notebook that receives the other one's content. */
  targetId: string
  targetName: string
}

export function MergeNotebookDialog({ open, onOpenChange, targetId, targetName }: MergeNotebookDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="sm:max-w-[500px]"
        // Rendered from inside clickable notebook cards: keep clicks in here.
        onClick={(event) => event.stopPropagation()}
      >
        {open && (
          <MergeNotebookForm
            targetId={targetId}
            targetName={targetName}
            onClose={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function MergeNotebookForm({
  targetId,
  targetName,
  onClose,
}: {
  targetId: string
  targetName: string
  onClose: () => void
}) {
  const { t } = useTranslation()
  const selectId = useId()
  const checkboxId = useId()
  const [otherId, setOtherId] = useState('')
  const [deleteOther, setDeleteOther] = useState(false)
  const { data: active, isLoading: activeLoading } = useNotebooks(false)
  const { data: archived } = useNotebooks(true)
  const merge = useMergeNotebook()

  const candidates = useMemo(
    () => [...(active ?? []), ...(archived ?? [])].filter((notebook) => notebook.id !== targetId),
    [active, archived, targetId]
  )

  const handleMerge = () => {
    if (!otherId || merge.isPending) return
    merge.mutate(
      {
        targetId,
        data: { source_notebook_id: otherId, delete_source_notebook: deleteOther },
      },
      { onSuccess: onClose }
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('organization.mergeTitle')}</DialogTitle>
        <DialogDescription className="break-words">
          {t('organization.mergeTarget', { name: targetName })}
        </DialogDescription>
      </DialogHeader>
      <div className="space-y-4 text-sm">
        <p>{t('organization.mergeExplanation')}</p>
        <div className="space-y-2">
          <Label htmlFor={selectId}>{t('organization.mergeOther')}</Label>
          {!activeLoading && candidates.length === 0 ? (
            <p className="text-muted-foreground">{t('organization.mergeNoOther')}</p>
          ) : (
            <Select value={otherId} onValueChange={setOtherId} disabled={merge.isPending}>
              <SelectTrigger id={selectId} className="w-full">
                <SelectValue placeholder={t('organization.mergeOtherPlaceholder')} />
              </SelectTrigger>
              <SelectContent>
                {candidates.map((notebook) => (
                  <SelectItem key={notebook.id} value={notebook.id}>
                    {notebook.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </div>
        <div className="flex items-start gap-2">
          <Checkbox
            id={checkboxId}
            checked={deleteOther}
            onCheckedChange={(checked) => setDeleteOther(checked === true)}
            disabled={merge.isPending}
            className="mt-0.5"
          />
          <Label htmlFor={checkboxId} className="font-normal leading-snug">
            {t('organization.mergeDeleteOther')}
          </Label>
        </div>
      </div>
      <DialogFooter className="gap-2 sm:gap-0">
        <Button variant="outline" onClick={onClose} disabled={merge.isPending}>
          {t('common.cancel')}
        </Button>
        <Button onClick={handleMerge} disabled={!otherId || merge.isPending}>
          {merge.isPending ? (
            <>
              <Loader2 className="h-4 w-4 mr-2 animate-spin" aria-hidden />
              {t('common.processing')}
            </>
          ) : (
            t('organization.mergeConfirm')
          )}
        </Button>
      </DialogFooter>
    </>
  )
}
