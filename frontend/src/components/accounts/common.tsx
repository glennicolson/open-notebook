'use client'

import { ComponentProps, ReactNode } from 'react'
import { AlertCircle, Copy } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import { useTranslation } from '@/lib/hooks/use-translation'

/** A plain select: the role and filter pickers need nothing more. */
export function NativeSelect({ className, ...props }: ComponentProps<'select'>) {
  return (
    <select
      className={cn('h-9 rounded-md border border-input bg-card px-2 text-sm disabled:opacity-50', className)}
      {...props}
    />
  )
}

/** A value shown once with a copy button (a token, a link, a setup code). */
export function CopyField({ id, label, value }: { id: string; label: string; value: string }) {
  const { t } = useTranslation()
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      toast.success(t('accounts.copied'))
    } catch (error) {
      console.error('Could not copy:', error)
    }
  }
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex gap-2">
        <Input id={id} readOnly value={value} className="font-mono text-xs" onFocus={(e) => e.target.select()} />
        <Button type="button" variant="outline" size="sm" onClick={() => void copy()} aria-label={`${t('accounts.copy')}: ${label}`}>
          <Copy className="h-4 w-4" />
        </Button>
      </div>
    </div>
  )
}

/** The current password, asked again before a change that matters. */
export function PasswordConfirmField({
  id,
  value,
  onChange,
  disabled,
  hint,
}: {
  id: string
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  hint?: string
}) {
  const { t } = useTranslation()
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{t('accounts.currentPassword')}</Label>
      <Input
        id={id}
        type="password"
        autoComplete="current-password"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
      />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  )
}

export function ErrorLine({ children }: { children: ReactNode }) {
  if (!children) return null
  return (
    <div role="alert" className="flex items-start gap-2 text-sm text-destructive">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{children}</span>
    </div>
  )
}

/** A date and time in the reader's language, or a dash. */
export function useWhen() {
  const { language } = useTranslation()
  return (value?: string | null) => (value ? new Date(value).toLocaleString(language) : '—')
}

/** The role names, translated. */
export function useRoleLabel() {
  const { t } = useTranslation()
  return (role?: string | null) =>
    role === 'admin'
      ? t('accounts.roleAdmin')
      : role === 'editor'
        ? t('accounts.roleEditor')
        : role === 'viewer'
          ? t('accounts.roleViewer')
          : (role ?? '')
}
