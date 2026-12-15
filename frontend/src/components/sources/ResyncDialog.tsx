'use client'

import { Loader2, RefreshCw } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import type { ResyncPolicyValue } from '@/lib/api/sources-batch'
import {
  useCheckNotebookUpdates,
  useResyncPolicy,
  useSetResyncPolicy,
} from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatDateTime } from '@/lib/utils/date-locale'

interface ResyncDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
}

const POLICIES: { value: ResyncPolicyValue; key: string }[] = [
  { value: 'off', key: 'sourcesBatch.policyOff' },
  { value: 'daily', key: 'sourcesBatch.policyDaily' },
  { value: 'weekly', key: 'sourcesBatch.policyWeekly' },
]

/** How often this notebook's web and connector sources are checked for changes. */
export function ResyncDialog({ open, onOpenChange, notebookId }: ResyncDialogProps) {
  const { t, language } = useTranslation()
  const { data: policy } = useResyncPolicy(notebookId, open)
  const setPolicy = useSetResyncPolicy(notebookId)
  const checkAll = useCheckNotebookUpdates(notebookId)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t('sourcesBatch.resyncTitle')}</DialogTitle>
          <DialogDescription>{t('sourcesBatch.resyncDesc')}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="resync-policy">{t('sourcesBatch.resyncPolicy')}</Label>
            <Select
              value={policy?.policy ?? 'off'}
              onValueChange={(value) => setPolicy.mutate(value as ResyncPolicyValue)}
              disabled={!policy || setPolicy.isPending}
            >
              <SelectTrigger id="resync-policy">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {POLICIES.map(({ value, key }) => (
                  <SelectItem key={value} value={value}>
                    {t(key)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {policy?.next_run_at && (
            <p className="text-xs text-muted-foreground">
              {t('sourcesBatch.nextCheck', { when: formatDateTime(policy.next_run_at, language) })}
            </p>
          )}
          {policy?.last_run_at && (
            <p className="text-xs text-muted-foreground">
              {t('sourcesBatch.lastCheckAll', { when: formatDateTime(policy.last_run_at, language) })}
            </p>
          )}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {t('common.close')}
          </Button>
          <Button type="button" onClick={() => checkAll.mutate()} disabled={checkAll.isPending}>
            {checkAll.isPending ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="mr-2 h-4 w-4" />
            )}
            {t('sourcesBatch.checkAllNow')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
