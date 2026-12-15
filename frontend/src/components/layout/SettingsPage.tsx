import { AppShell } from './AppShell'

/** The frame of a settings page whose cards bring their own titles. */
export function SettingsPage({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-4 sm:p-6">
          <div className="max-w-4xl">
            <h1 className="font-display text-2xl font-bold tracking-tight">{title}</h1>
            {children}
          </div>
        </div>
      </div>
    </AppShell>
  )
}
