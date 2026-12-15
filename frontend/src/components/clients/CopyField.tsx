'use client'

import { useState } from 'react'
import { Check, Copy } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'

interface CopyFieldProps {
  id: string
  label: string
  value: string
  hint?: string
  /** A read-only textarea instead of a one-line input (code snippets). */
  multiline?: boolean
  className?: string
}

/** A read-only value with a copy button: keys, URLs, config snippets. */
export function CopyField({ id, label, value, hint, multiline = false, className }: CopyFieldProps) {
  const { t } = useTranslation()
  const { toast } = useToast()
  const [copied, setCopied] = useState(false)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
    } catch {
      setCopied(false)
      toast({ title: t('common.error'), description: t('clients.copyFailed'), variant: 'destructive' })
    }
  }

  return (
    <div className={cn('space-y-1.5', className)}>
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor={id}>{label}</Label>
        <Button type="button" variant="outline" size="sm" onClick={handleCopy}>
          {copied ? <Check className="h-4 w-4 mr-1" /> : <Copy className="h-4 w-4 mr-1" />}
          {copied ? t('clients.copied') : t('clients.copy')}
        </Button>
      </div>
      {multiline ? (
        <Textarea
          id={id}
          readOnly
          value={value}
          rows={Math.min(Math.max(value.split('\n').length, 2), 14)}
          className="font-mono text-xs"
          onFocus={(event) => event.currentTarget.select()}
        />
      ) : (
        <Input
          id={id}
          readOnly
          value={value}
          className="font-mono text-xs"
          onFocus={(event) => event.currentTarget.select()}
        />
      )}
      {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
    </div>
  )
}
