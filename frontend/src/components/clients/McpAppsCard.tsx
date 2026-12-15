'use client'

import { useSyncExternalStore } from 'react'
import { AppWindow, ExternalLink, KeyRound, Puzzle } from 'lucide-react'

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { useTranslation } from '@/lib/hooks/use-translation'

import { CopyField } from './CopyField'

// This fork's branch: the clients/ folders do not exist upstream.
const REPO_URL = 'https://github.com/glennicolson/open-notebook'
const REPO_BRANCH = 'feat/twenty-recommendations'
/** Stands in for the user's key in the snippets; language-neutral on purpose. */
export const ACCESS_KEY_PLACEHOLDER = 'YOUR_ACCESS_KEY'

const APPS = [
  {
    folder: 'browser-extension',
    nameKey: 'clients.apps.browserExtension.name',
    descKey: 'clients.apps.browserExtension.desc',
  },
  {
    folder: 'obsidian-plugin',
    nameKey: 'clients.apps.obsidian.name',
    descKey: 'clients.apps.obsidian.desc',
  },
  { folder: 'emacs', nameKey: 'clients.apps.emacs.name', descKey: 'clients.apps.emacs.desc' },
  { folder: 'desktop', nameKey: 'clients.apps.desktop.name', descKey: 'clients.apps.desktop.desc' },
  { folder: 'mobile', nameKey: 'clients.apps.mobile.name', descKey: 'clients.apps.mobile.desc' },
] as const

const noSubscribe = () => () => {}

/** The MCP endpoint of this instance: the web app proxies /mcp to the API. */
export function useMcpUrl(): string {
  return useSyncExternalStore(
    noSubscribe,
    () => `${window.location.origin}/mcp`,
    () => '/mcp'
  )
}

/** Config snippets per client, for a given server URL. */
export function mcpSnippets(url: string, key: string = ACCESS_KEY_PLACEHOLDER) {
  const header = `Authorization: Bearer ${key}`
  return {
    claudeCode: `claude mcp add --transport http open-notebook ${url} \\\n  --header "${header}"`,
    claudeDesktop: JSON.stringify(
      {
        mcpServers: {
          'open-notebook': {
            command: 'npx',
            args: ['-y', 'mcp-remote', url, '--header', header],
          },
        },
      },
      null,
      2
    ),
    cursor: JSON.stringify(
      {
        mcpServers: {
          'open-notebook': { url, headers: { Authorization: `Bearer ${key}` } },
        },
      },
      null,
      2
    ),
  }
}

export function McpAppsCard() {
  const { t } = useTranslation()
  const url = useMcpUrl()
  const snippets = mcpSnippets(url)

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Puzzle className="h-5 w-5" />
            {t('clients.mcp.title')}
          </CardTitle>
          <CardDescription>{t('clients.mcp.description')}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          <CopyField id="mcp-url" label={t('clients.mcp.urlLabel')} value={url} />

          <Alert>
            <KeyRound className="h-4 w-4" />
            <AlertTitle>{t('clients.mcp.authTitle')}</AlertTitle>
            <AlertDescription>
              <p>{t('clients.mcp.authDesc')}</p>
              <p className="mt-1">{t('clients.mcp.placeholderNote', { placeholder: ACCESS_KEY_PLACEHOLDER })}</p>
            </AlertDescription>
          </Alert>

          <CopyField
            id="mcp-claude-code"
            label={t('clients.mcp.claudeCode')}
            hint={t('clients.mcp.claudeCodeHint')}
            value={snippets.claudeCode}
            multiline
          />
          <CopyField
            id="mcp-claude-desktop"
            label={t('clients.mcp.claudeDesktop')}
            hint={t('clients.mcp.claudeDesktopHint')}
            value={snippets.claudeDesktop}
            multiline
          />
          <CopyField
            id="mcp-cursor"
            label={t('clients.mcp.cursor')}
            hint={t('clients.mcp.cursorHint')}
            value={snippets.cursor}
            multiline
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <AppWindow className="h-5 w-5" />
            {t('clients.apps.title')}
          </CardTitle>
          <CardDescription>{t('clients.apps.description')}</CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="divide-y rounded-md border">
            {APPS.map((app) => (
              <li key={app.folder} className="flex flex-wrap items-start justify-between gap-2 p-4">
                <div className="space-y-0.5 min-w-0">
                  <p className="font-medium">{t(app.nameKey)}</p>
                  <p className="text-sm text-muted-foreground">{t(app.descKey)}</p>
                </div>
                <a
                  href={`${REPO_URL}/tree/${REPO_BRANCH}/clients/${app.folder}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-sm text-primary hover:underline shrink-0"
                >
                  {t('clients.apps.docs')}
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  )
}
