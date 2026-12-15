'use client'

import { useState } from 'react'
import { AlertTriangle, Info, Loader2, Send } from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Separator } from '@/components/ui/separator'
import { parseUserIds } from '@/lib/api/telegram'
import { TelegramUserLinks } from '@/components/clients/TelegramUserLinks'
import { useNotebooks } from '@/lib/hooks/use-notebooks'
import {
  useClearTelegramToken,
  useSetTelegramToken,
  useTelegramSettings,
  useTestTelegram,
  useUpdateTelegramSettings,
} from '@/lib/hooks/use-telegram'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatDateTime } from '@/lib/utils/date-locale'

// Radix Select has no empty value: this stands for "no default notebook".
const NO_NOTEBOOK = '__none__'

type Scope = 'library' | 'notebook'

export function TelegramBotCard() {
  const { t, language } = useTranslation()
  const { data: settings, isLoading } = useTelegramSettings()
  const { data: notebooks = [] } = useNotebooks(false)
  const update = useUpdateTelegramSettings()
  const setToken = useSetTelegramToken()
  const clearToken = useClearTelegramToken()
  const test = useTestTelegram()

  // Drafts stay null until the user edits a field, so the form shows the
  // saved values until then (as in the other settings cards).
  const [tokenDraft, setTokenDraft] = useState('')
  const [enabledDraft, setEnabledDraft] = useState<boolean | null>(null)
  const [usersDraft, setUsersDraft] = useState<string | null>(null)
  const [notebookDraft, setNotebookDraft] = useState<string | null>(null)
  const [scopeDraft, setScopeDraft] = useState<Scope | null>(null)
  const [confirmClear, setConfirmClear] = useState(false)

  const enabled = enabledDraft ?? settings?.enabled ?? false
  const users = usersDraft ?? (settings?.allowed_user_ids ?? []).join(', ')
  const notebook = notebookDraft ?? settings?.default_notebook_id ?? NO_NOTEBOOK
  const scope: Scope = scopeDraft ?? settings?.answer_scope ?? 'library'

  const handleSave = () => {
    update.mutate(
      {
        enabled,
        allowed_user_ids: parseUserIds(users),
        // "" clears the default notebook.
        default_notebook_id: notebook === NO_NOTEBOOK ? '' : notebook,
        answer_scope: scope,
      },
      {
        onSuccess: () => {
          setEnabledDraft(null)
          setUsersDraft(null)
          setNotebookDraft(null)
          setScopeDraft(null)
        },
      }
    )
  }

  const handleSaveToken = () => {
    const token = tokenDraft.trim()
    if (!token) return
    setToken.mutate(token, { onSuccess: () => setTokenDraft('') })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Send className="h-5 w-5" />
          {t('clients.telegram.title')}
        </CardTitle>
        <CardDescription>{t('clients.telegram.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <Alert>
          <Info className="h-4 w-4" />
          <AlertTitle>{t('clients.telegram.processTitle')}</AlertTitle>
          <AlertDescription>
            <p>{t('clients.telegram.processNote')}</p>
            <code className="mt-1 block font-mono text-xs">make telegram-bot</code>
            <code className="block font-mono text-xs">uv run python -m api.telegram_bot</code>
            <p className="mt-1">{t('clients.telegram.localOnlyNote')}</p>
          </AlertDescription>
        </Alert>

        {isLoading ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t('common.loading')}
          </div>
        ) : (
          <>
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium">{t('clients.telegram.statusLabel')}</span>
                {settings?.has_token ? (
                  <Badge variant="secondary" className="font-mono">
                    {t('clients.telegram.tokenSavedHint', { hint: settings.token_hint ?? '' })}
                  </Badge>
                ) : (
                  <Badge variant="outline">{t('clients.telegram.noToken')}</Badge>
                )}
                {settings?.bot_username ? (
                  <Badge variant="default">@{settings.bot_username}</Badge>
                ) : null}
                <Badge variant={settings?.enabled ? 'default' : 'outline'}>
                  {settings?.enabled ? t('clients.telegram.on') : t('clients.telegram.off')}
                </Badge>
              </div>
              {settings?.last_poll ? (
                <p className="text-xs text-muted-foreground">
                  {t('clients.telegram.lastPoll', { date: formatDateTime(settings.last_poll, language) })}
                </p>
              ) : null}
              {settings?.last_error ? (
                <p className="flex items-start gap-1 text-xs text-destructive">
                  <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                  {t('clients.telegram.lastError', { error: settings.last_error })}
                </p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="telegram-token">{t('clients.telegram.tokenLabel')}</Label>
              <div className="flex flex-wrap gap-2">
                <Input
                  id="telegram-token"
                  type="password"
                  autoComplete="off"
                  className="flex-1 min-w-[12rem] font-mono"
                  value={tokenDraft}
                  placeholder={settings?.has_token ? '••••••••' : '123456789:AA…'}
                  onChange={(event) => setTokenDraft(event.target.value)}
                />
                <Button
                  onClick={handleSaveToken}
                  disabled={tokenDraft.trim().length < 10 || setToken.isPending}
                >
                  {setToken.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
                  {settings?.has_token ? t('clients.telegram.replaceToken') : t('clients.telegram.saveToken')}
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">{t('clients.telegram.tokenHint')}</p>
              <div className="flex flex-wrap gap-2 pt-1">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => test.mutate()}
                  disabled={!settings?.has_token || test.isPending}
                >
                  {test.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
                  {t('clients.telegram.test')}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  className="text-destructive"
                  onClick={() => setConfirmClear(true)}
                  disabled={!settings?.has_token || clearToken.isPending}
                >
                  {t('clients.telegram.clearToken')}
                </Button>
              </div>
            </div>

            <Separator />

            <div className="flex items-start gap-2">
              <Checkbox
                id="telegram-enabled"
                checked={enabled}
                onCheckedChange={(checked) => setEnabledDraft(checked === true)}
              />
              <div className="space-y-0.5">
                <Label htmlFor="telegram-enabled">{t('clients.telegram.enabledLabel')}</Label>
                <p className="text-xs text-muted-foreground">{t('clients.telegram.enabledHint')}</p>
              </div>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="telegram-users">{t('clients.telegram.allowedUsersLabel')}</Label>
              <Input
                id="telegram-users"
                inputMode="numeric"
                className="font-mono"
                placeholder="123456789, 987654321"
                value={users}
                onChange={(event) => setUsersDraft(event.target.value)}
              />
              <p className="text-xs text-muted-foreground">{t('clients.telegram.allowedUsersHint')}</p>
            </div>

            {settings ? <TelegramUserLinks settings={settings} /> : null}

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="telegram-notebook">{t('clients.telegram.defaultNotebookLabel')}</Label>
                <Select value={notebook} onValueChange={setNotebookDraft}>
                  <SelectTrigger id="telegram-notebook" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={NO_NOTEBOOK}>{t('clients.telegram.noDefaultNotebook')}</SelectItem>
                    {notebooks.map((item) => (
                      <SelectItem key={item.id} value={item.id}>
                        {item.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <p className="text-xs text-muted-foreground">
                  {t('clients.telegram.defaultNotebookHint')}
                </p>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="telegram-scope">{t('clients.telegram.answerScopeLabel')}</Label>
                <Select value={scope} onValueChange={(value) => setScopeDraft(value as Scope)}>
                  <SelectTrigger id="telegram-scope" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="library">{t('clients.telegram.scopeLibrary')}</SelectItem>
                    <SelectItem value="notebook">{t('clients.telegram.scopeNotebook')}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="flex justify-end">
              <Button onClick={handleSave} disabled={!settings || update.isPending}>
                {update.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
                {t('common.save')}
              </Button>
            </div>
          </>
        )}
      </CardContent>

      <ConfirmDialog
        open={confirmClear}
        onOpenChange={setConfirmClear}
        title={t('clients.telegram.clearTokenTitle')}
        description={t('clients.telegram.clearTokenDesc')}
        confirmText={t('clients.telegram.clearToken')}
        confirmVariant="destructive"
        onConfirm={() => {
          clearToken.mutate()
          setConfirmClear(false)
        }}
      />
    </Card>
  )
}
