'use client'

import { usePathname } from 'next/navigation'
import { AppSidebar } from './AppSidebar'
import { MobileNav } from './MobileNav'
import { isSettingsPath } from './navigation'
import { SettingsNav } from './SettingsNav'
import { SetupBanner } from './SetupBanner'
import { WorkerHealthBanner } from './WorkerHealthBanner'

interface AppShellProps {
  children: React.ReactNode
}

export function AppShell({ children }: AppShellProps) {
  const inSettings = isSettingsPath(usePathname() ?? '')
  return (
    // dvh: the visible height on phones, where 100vh hides content behind
    // the browser's toolbars.
    <div className="flex h-dvh overflow-hidden">
      {/* Phones get the bottom navigation instead of the sidebar. */}
      <div className="hidden h-full md:flex">
        <AppSidebar />
      </div>
      <main className="flex-1 flex flex-col min-h-0 min-w-0 overflow-hidden pb-[calc(4rem+env(safe-area-inset-bottom))] md:pb-0">
        <SetupBanner />
        <WorkerHealthBanner />
        {inSettings ? (
          <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
            <SettingsNav />
            <div className="flex min-h-0 min-w-0 flex-1 flex-col">{children}</div>
          </div>
        ) : (
          children
        )}
      </main>
      <MobileNav />
    </div>
  )
}
