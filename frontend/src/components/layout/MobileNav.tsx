'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { Book, CircleDot, Inbox, LogOut, Menu, Search } from 'lucide-react'

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useAuth } from '@/lib/hooks/use-auth'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import { useNavigation } from './navigation'

/**
 * Bottom navigation for phones (below the md breakpoint), where the sidebar
 * is hidden: the four places used most on the go, and everything else
 * under "More".
 */
export function MobileNav() {
  const { t } = useTranslation()
  const pathname = usePathname() ?? ''
  const { logout } = useAuth()
  const { main: navigation } = useNavigation()

  const items = [
    { href: '/notebooks', label: t('navigation.notebooks'), icon: Book },
    { href: '/search', label: t('voice.nav.ask'), icon: Search },
    { href: '/capture', label: t('voice.nav.capture'), icon: Inbox },
    { href: '/record', label: t('voice.nav.record'), icon: CircleDot },
  ]
  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`)

  return (
    <nav
      aria-label={t('voice.nav.mobileLabel')}
      className="fixed inset-x-0 bottom-0 z-40 border-t bg-sidebar pb-[env(safe-area-inset-bottom)] md:hidden"
    >
      <ul className="grid h-16 grid-cols-5">
        {items.map(({ href, label, icon: Icon }) => (
          <li key={href}>
            <Link
              href={href}
              aria-current={isActive(href) ? 'page' : undefined}
              className={cn(
                'flex h-full flex-col items-center justify-center gap-1 text-[11px] text-sidebar-foreground/80',
                isActive(href) && 'font-semibold text-sidebar-foreground'
              )}
            >
              <Icon className={cn('h-5 w-5', isActive(href) && 'text-teal')} />
              <span className="max-w-full truncate px-1">{label}</span>
            </Link>
          </li>
        ))}
        <li>
          <DropdownMenu>
            <DropdownMenuTrigger
              className="flex h-full w-full flex-col items-center justify-center gap-1 text-[11px] text-sidebar-foreground/80"
              aria-label={t('voice.nav.more')}
            >
              <Menu className="h-5 w-5" />
              <span>{t('voice.nav.more')}</span>
            </DropdownMenuTrigger>
            <DropdownMenuContent side="top" align="end" className="max-h-[70dvh] w-56 overflow-y-auto">
              {navigation.map((section) => (
                <div key={section.title}>
                  <DropdownMenuLabel className="text-xs text-muted-foreground">{section.title}</DropdownMenuLabel>
                  {section.items.map((item) => (
                    <DropdownMenuItem key={item.href} asChild>
                      <Link href={item.href} className="gap-2">
                        <item.icon className={cn('h-4 w-4', item.iconClass)} />
                        {item.name}
                      </Link>
                    </DropdownMenuItem>
                  ))}
                </div>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => logout()} className="gap-2">
                <LogOut className="h-4 w-4" />
                {t('common.signOut')}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </li>
      </ul>
    </nav>
  )
}
