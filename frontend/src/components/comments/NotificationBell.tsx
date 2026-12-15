'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { formatDistanceToNow } from 'date-fns'
import { Bell } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  useNotificationActions,
  useNotifications,
  useUnreadNotifications,
} from '@/lib/hooks/use-comments'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getDateLocale } from '@/lib/utils/date-locale'
import type { NotificationItem } from '@/lib/api/comments'
import { cn } from '@/lib/utils'

/** Where a notification leads: its notebook, with the thread open. */
export function notificationHref(item: NotificationItem): string | null {
  if (!item.notebook_id) return null
  const thread = item.thread_id || item.comment_id
  const base = `/notebooks/${encodeURIComponent(item.notebook_id)}`
  return thread ? `${base}?comment=${encodeURIComponent(thread)}` : base
}

/**
 * The bell: mentions and replies for the signed-in person. Only shown when
 * the instance has accounts (without them there is nobody to notify).
 */
export function NotificationBell({ collapsed = false }: { collapsed?: boolean }) {
  const { multiUser } = useAccountRole()
  if (!multiUser) return null
  return <Bell_ collapsed={collapsed} />
}

function Bell_({ collapsed }: { collapsed: boolean }) {
  const { t, language } = useTranslation()
  const router = useRouter()
  const [open, setOpen] = useState(false)
  const { data: unread = 0 } = useUnreadNotifications()
  const { data } = useNotifications(open)
  const { markRead, markAllRead } = useNotificationActions()
  const label = unread > 0
    ? t('collab.comments.notifications.bellLabelUnread', { count: unread })
    : t('collab.comments.notifications.bellLabel')

  const openItem = (item: NotificationItem) => {
    if (!item.read) markRead.mutate(item.id)
    const href = notificationHref(item)
    setOpen(false)
    if (href) router.push(href)
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          className={cn('relative', collapsed ? 'h-9 w-9 p-0' : 'w-full justify-start gap-2')}
          aria-label={label}
          data-testid="notification-bell"
        >
          <Bell className="h-4 w-4" />
          {!collapsed && <span>{t('collab.comments.notifications.title')}</span>}
          {unread > 0 && (
            <span
              className={cn(
                'rounded-full bg-primary px-1.5 text-[10px] font-semibold leading-4 text-primary-foreground',
                collapsed ? 'absolute -right-0.5 -top-0.5' : 'ml-auto'
              )}
              data-testid="notification-count"
            >
              {unread > 99 ? '99+' : unread}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent side={collapsed ? 'right' : 'top'} align="start" className="w-80 p-0">
        <div className="flex items-center justify-between border-b border-border px-3 py-2">
          <span className="text-sm font-medium">{t('collab.comments.notifications.title')}</span>
          {unread > 0 && (
            <Button
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs"
              onClick={() => markAllRead.mutate()}
            >
              {t('collab.comments.notifications.markAllRead')}
            </Button>
          )}
        </div>
        <div className="max-h-96 overflow-y-auto">
          {(data?.notifications ?? []).length === 0 ? (
            <p className="px-3 py-6 text-center text-sm text-muted-foreground">
              {t('collab.comments.notifications.empty')}
            </p>
          ) : (
            data?.notifications.map(item => {
              const name = item.actor_name || t('collab.comments.someone')
              const line = item.kind === 'mention'
                ? t('collab.comments.notifications.mentioned', { name, notebook: item.notebook_name })
                : t('collab.comments.notifications.replied', { name, notebook: item.notebook_name })
              return (
                <button
                  key={item.id}
                  type="button"
                  data-testid="notification-item"
                  className={cn(
                    'flex w-full flex-col gap-0.5 border-b border-border px-3 py-2 text-left last:border-0 hover:bg-accent/60',
                    !item.read && 'bg-fern-tint/40'
                  )}
                  onClick={() => openItem(item)}
                >
                  <span className={cn('text-sm', !item.read && 'font-medium')}>{line}</span>
                  {item.excerpt && (
                    <span className="line-clamp-2 text-xs text-muted-foreground">{item.excerpt}</span>
                  )}
                  {item.created && (
                    <span className="text-[10px] text-muted-foreground">
                      {formatDistanceToNow(new Date(item.created), {
                        addSuffix: true,
                        locale: getDateLocale(language),
                      })}
                    </span>
                  )}
                </button>
              )
            })
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}
