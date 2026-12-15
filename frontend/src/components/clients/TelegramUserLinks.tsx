'use client'

import { Link2, Loader2, Unlink } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import type { TelegramSettings } from '@/lib/api/telegram'
import { useUsers } from '@/lib/hooks/use-accounts'
import { useLinkTelegramUser, useUnlinkTelegramUser } from '@/lib/hooks/use-telegram'
import { useTranslation } from '@/lib/hooks/use-translation'

// Radix Select has no empty value: this stands for "not linked".
const NOT_LINKED = '__none__'

/**
 * Which Open Notebook account each allow-listed Telegram user acts as
 * (ADR-045). The bot answers a Telegram user only as their linked account,
 * with that account's notebooks and permissions.
 */
export function TelegramUserLinks({ settings }: { settings: TelegramSettings }) {
  const { t } = useTranslation()
  const { data: users = [], isLoading } = useUsers()
  const link = useLinkTelegramUser()
  const unlink = useUnlinkTelegramUser()
  const allowed = settings.allowed_user_ids ?? []
  const links = new Map((settings.user_links ?? []).map((item) => [item.telegram_id, item]))
  const enabledUsers = users.filter((user) => !user.disabled)
  const busy = link.isPending || unlink.isPending

  return (
    <div className="space-y-2" data-testid="telegram-user-links">
      <div className="space-y-0.5">
        <Label className="flex items-center gap-1.5">
          <Link2 className="h-4 w-4" />
          {t('collab.jobs.telegramLinks.title')}
        </Label>
        <p className="text-xs text-muted-foreground">{t('collab.jobs.telegramLinks.description')}</p>
      </div>
      {isLoading ? (
        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
      ) : users.length === 0 ? (
        <p className="text-xs text-muted-foreground">{t('collab.jobs.telegramLinks.noAccounts')}</p>
      ) : allowed.length === 0 ? (
        <p className="text-xs text-muted-foreground">{t('collab.jobs.telegramLinks.noAllowed')}</p>
      ) : (
        <ul className="space-y-2">
          {allowed.map((telegramId) => {
            const current = links.get(telegramId)
            return (
              <li
                key={telegramId}
                className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2"
              >
                <span className="font-mono text-sm">
                  {t('collab.jobs.telegramLinks.telegramId', { id: telegramId })}
                </span>
                <Select
                  value={current?.user_id ?? NOT_LINKED}
                  disabled={busy}
                  onValueChange={(value) => {
                    if (value === NOT_LINKED) unlink.mutate(telegramId)
                    else link.mutate({ telegramId, userId: value })
                  }}
                >
                  <SelectTrigger
                    className="w-56"
                    aria-label={t('collab.jobs.telegramLinks.account')}
                  >
                    <SelectValue placeholder={t('collab.jobs.telegramLinks.choose')} />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NOT_LINKED}>{t('collab.jobs.telegramLinks.notLinkedOption')}</SelectItem>
                    {enabledUsers.map((user) => (
                      <SelectItem key={user.id} value={user.id}>
                        {user.display_name || user.username}
                      </SelectItem>
                    ))}
                    {current && !enabledUsers.some((user) => user.id === current.user_id) ? (
                      <SelectItem value={current.user_id}>
                        {current.display_name || current.username || current.user_id}
                      </SelectItem>
                    ) : null}
                  </SelectContent>
                </Select>
                {!current ? (
                  <Badge variant="outline">{t('collab.jobs.telegramLinks.notLinked')}</Badge>
                ) : current.disabled ? (
                  <Badge variant="destructive">{t('collab.jobs.telegramLinks.disabled')}</Badge>
                ) : null}
                {current ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={busy}
                    onClick={() => unlink.mutate(telegramId)}
                  >
                    <Unlink className="mr-1 h-3.5 w-3.5" />
                    {t('collab.jobs.telegramLinks.unlink')}
                  </Button>
                ) : null}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
