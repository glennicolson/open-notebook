'use client'

import Link from 'next/link'
import { ShieldCheck } from 'lucide-react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { usePrivacyStatus } from '@/lib/hooks/use-privacy'
import { useTranslation } from '@/lib/hooks/use-translation'

/**
 * Shown in the sidebar on every page while local-only mode is on, so it is
 * never a surprise that a cloud model was refused. Renders nothing otherwise
 * (including while the status is loading or could not be read).
 */
export function LocalOnlyIndicator({ collapsed = false }: { collapsed?: boolean }) {
  const { t } = useTranslation()
  const { data: status } = usePrivacyStatus()

  if (!status?.local_only) return null

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Link
          href="/privacy"
          data-testid="local-only-indicator"
          aria-label={t('privacy.indicatorTooltip')}
          className={cn(
            'flex items-center gap-2 rounded-md bg-fern-tint text-xs font-semibold text-sidebar-foreground',
            collapsed ? 'justify-center p-2' : 'px-3 py-1.5',
          )}
        >
          <ShieldCheck className="h-4 w-4 shrink-0 text-fern" />
          {!collapsed && <span>{t('privacy.indicator')}</span>}
        </Link>
      </TooltipTrigger>
      <TooltipContent side="right" className="max-w-64">
        {t('privacy.indicatorTooltip')}
      </TooltipContent>
    </Tooltip>
  )
}
