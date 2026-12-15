'use client'

import { AppShell } from '@/components/layout/AppShell'
import { UsageDashboard } from '@/components/usage/UsageDashboard'

export default function UsagePage() {
  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-4 sm:p-6">
          <div className="max-w-5xl mx-auto space-y-6">
            <UsageDashboard />
          </div>
        </div>
      </div>
    </AppShell>
  )
}
