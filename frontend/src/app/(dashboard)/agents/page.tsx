'use client'

import { AppShell } from '@/components/layout/AppShell'
import { AgentConversations } from '@/components/agents/AgentConversations'
import { CustomAgentsManager } from '@/components/agents/CustomAgentsManager'
import { FlowsBuilder } from '@/components/agents/FlowsBuilder'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useTranslation } from '@/lib/hooks/use-translation'

export default function AgentsPage() {
  const { t } = useTranslation()
  return (
    <AppShell>
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-6">
        <div className="flex-shrink-0">
          <h1 className="font-display text-2xl font-bold tracking-tight">{t('agents.title')}</h1>
          <p className="mt-1 text-muted-foreground">{t('agents.description')}</p>
        </div>
        <Tabs defaultValue="chat" className="flex min-h-0 flex-1 flex-col">
          <TabsList>
            <TabsTrigger value="chat">{t('agents.tabChat')}</TabsTrigger>
            <TabsTrigger value="agents">{t('agents.tabAgents')}</TabsTrigger>
            <TabsTrigger value="flows">{t('agents.tabFlows')}</TabsTrigger>
          </TabsList>
          <TabsContent value="chat" className="flex min-h-0 flex-1 flex-col">
            <AgentConversations />
          </TabsContent>
          <TabsContent value="agents" className="max-w-4xl">
            <CustomAgentsManager />
          </TabsContent>
          <TabsContent value="flows" className="max-w-4xl">
            <FlowsBuilder />
          </TabsContent>
        </Tabs>
      </div>
    </AppShell>
  )
}
