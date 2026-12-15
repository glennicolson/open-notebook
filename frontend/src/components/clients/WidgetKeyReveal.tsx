'use client'

import { AlertTriangle } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import type { WidgetWithKey } from '@/lib/api/widgets'
import { useTranslation } from '@/lib/hooks/use-translation'

import { CopyField } from './CopyField'

/**
 * The widget key and its embed code, right after create or rotate. The
 * server keeps only a hash, so this is the one time they can be copied.
 */
export function WidgetKeyReveal({ widget }: { widget: WidgetWithKey }) {
  const { t } = useTranslation()
  return (
    <div className="space-y-4">
      <Alert className="bg-warn-tint text-warn border-warn/30">
        <AlertTriangle className="h-4 w-4" />
        <AlertTitle>{t('clients.widgets.keyTitle')}</AlertTitle>
        <AlertDescription>{t('clients.widgets.keyWarning')}</AlertDescription>
      </Alert>
      <CopyField id={`widget-key-${widget.id}`} label={t('clients.widgets.keyLabel')} value={widget.key} />
      <CopyField
        id={`widget-snippet-${widget.id}`}
        label={t('clients.widgets.snippetLabel')}
        value={widget.embed_snippet}
        hint={t('clients.widgets.snippetHint')}
        multiline
      />
    </div>
  )
}
