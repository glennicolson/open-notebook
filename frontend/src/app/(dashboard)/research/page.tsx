'use client'

import { useState } from 'react'

import { OptionalNotebookSelect } from '@/components/agents/shared'
import { AppShell } from '@/components/layout/AppShell'
import { ResearchRuns } from '@/components/research/ResearchRuns'
import { ResearchSchedules } from '@/components/research/ResearchSchedules'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useTranslation } from '@/lib/hooks/use-translation'

export default function ResearchPage() {
  const { t } = useTranslation()
  const [notebookId, setNotebookId] = useState<string | null>(null)

  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto p-6">
        <div className="mb-4">
          <h1 className="font-display text-2xl font-bold tracking-tight">{t('agents.researchTitle')}</h1>
          <p className="mt-1 text-muted-foreground">{t('agents.researchDesc')}</p>
        </div>
        <OptionalNotebookSelect
          className="mb-4 max-w-sm"
          label={t('agents.notebook')}
          noneLabel={t('agents.chooseNotebook')}
          value={notebookId}
          onChange={setNotebookId}
        />
        {notebookId ? (
          <Tabs defaultValue="runs">
            <TabsList>
              <TabsTrigger value="runs">{t('agents.tabRuns')}</TabsTrigger>
              <TabsTrigger value="schedules">{t('agents.tabSchedules')}</TabsTrigger>
            </TabsList>
            <TabsContent value="runs">
              <ResearchRuns key={notebookId} notebookId={notebookId} />
            </TabsContent>
            <TabsContent value="schedules" className="max-w-4xl">
              <ResearchSchedules notebookId={notebookId} />
            </TabsContent>
          </Tabs>
        ) : (
          <p className="text-sm text-muted-foreground">{t('agents.researchPickNotebook')}</p>
        )}
      </div>
    </AppShell>
  )
}
