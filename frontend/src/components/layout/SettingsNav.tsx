'use client'

import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'

import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import { activeHref, useNavigation } from './navigation'

/**
 * The second column on every settings page: all settings, by topic. On
 * narrower screens it is a single menu above the page.
 */
export function SettingsNav() {
  const { t } = useTranslation()
  const pathname = usePathname() ?? ''
  const router = useRouter()
  const { settings } = useNavigation()
  const active = activeHref(settings, pathname)

  return (
    <>
      <div className="border-b px-4 py-2 sm:px-6 lg:hidden">
        <select
          aria-label={t('settingsNav.label')}
          className="h-10 w-full rounded-md border bg-popover px-3 text-sm"
          value={active ?? ''}
          onChange={(event) => router.push(event.target.value)}
        >
          {settings.map((section) => (
            <optgroup key={section.title} label={section.title}>
              {section.items.map((item) => (
                <option key={item.href} value={item.href}>
                  {item.name}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </div>
      <nav
        aria-label={t('settingsNav.label')}
        className="hidden w-52 shrink-0 space-y-4 overflow-y-auto border-r px-3 py-6 lg:block"
      >
        {settings.map((section) => (
          <div key={section.title}>
            <h2 className="mb-1 px-2 text-xs font-semibold text-muted-foreground">{section.title}</h2>
            <ul>
              {section.items.map((item) => (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    aria-current={item.href === active ? 'page' : undefined}
                    className={cn(
                      'flex items-center gap-2 rounded-md px-2 py-1.5 text-[13px] hover:bg-muted',
                      item.href === active && 'bg-muted font-semibold'
                    )}
                  >
                    <item.icon className="h-4 w-4 shrink-0 opacity-85" aria-hidden />
                    <span>{item.name}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
    </>
  )
}
