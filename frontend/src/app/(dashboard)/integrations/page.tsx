'use client'

import { AppShell } from '@/components/layout/AppShell'
import { McpAppsCard } from '@/components/clients/McpAppsCard'
import { TelegramBotCard } from '@/components/clients/TelegramBotCard'
import { WidgetsSection } from '@/components/clients/WidgetsSection'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useAccountRole } from '@/lib/hooks/use-accounts'

export default function IntegrationsPage() {
  const { t } = useTranslation()
  // The Telegram bot is instance-wide: admins only (ADR-029).
  const { canManageInstance } = useAccountRole()

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-6">
          <div className="max-w-4xl space-y-6">
            <div className="space-y-1">
              <h1 className="font-display text-2xl font-bold tracking-tight">
                {t('clients.integrationsTitle')}
              </h1>
              <p className="text-sm text-muted-foreground">{t('clients.integrationsDesc')}</p>
            </div>

            <Tabs defaultValue="widgets">
              <TabsList>
                <TabsTrigger value="widgets">{t('clients.tabWidgets')}</TabsTrigger>
                {canManageInstance && (
                  <TabsTrigger value="telegram">{t('clients.tabTelegram')}</TabsTrigger>
                )}
                <TabsTrigger value="mcp">{t('clients.tabMcp')}</TabsTrigger>
              </TabsList>
              <TabsContent value="widgets" className="pt-4">
                <WidgetsSection />
              </TabsContent>
              {canManageInstance && (
                <TabsContent value="telegram" className="pt-4">
                  <TelegramBotCard />
                </TabsContent>
              )}
              <TabsContent value="mcp" className="pt-4">
                <McpAppsCard />
              </TabsContent>
            </Tabs>
          </div>
        </div>
      </div>
    </AppShell>
  )
}
