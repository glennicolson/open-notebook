import {
  Activity,
  BarChart3,
  Book,
  Bot,
  Brain,
  CircleDot,
  Database,
  FileCog,
  FileText,
  Globe,
  GraduationCap,
  Hammer,
  Inbox,
  LayoutGrid,
  Library,
  Mail,
  MessagesSquare,
  MessageSquareText,
  Mic,
  Plug,
  Search,
  Settings,
  Shapes,
  ShieldCheck,
  Shuffle,
  Sparkles,
  Telescope,
  UserCircle,
  Users,
  Volume2,
  Webhook,
  Waypoints,
  Wrench,
  type LucideIcon,
} from 'lucide-react'
import type { TFunction } from 'i18next'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'

export interface NavigationItem {
  name: string
  href: string
  icon: LucideIcon
  iconClass?: string
  /** Instance-wide settings: admins, or anyone while there are no accounts. */
  instanceAdmin?: boolean
  /** Only with user accounts, and only for admins. */
  adminOnly?: boolean
}

export interface NavigationSection {
  title: string
  items: NavigationItem[]
}

/**
 * The sidebar: places to work. Anything that configures the app belongs in
 * `getSettingsNavigation`, behind the single Settings entry.
 */
export const getNavigation = (t: TFunction): NavigationSection[] => [
  {
    title: t('navigation.collect'),
    items: [
      { name: t('navigation.sources'), href: '/sources', icon: FileText, iconClass: 'text-sage' },
      { name: t('voice.nav.capture'), href: '/capture', icon: Inbox },
      { name: t('voice.nav.record'), href: '/record', icon: CircleDot },
    ],
  },
  {
    title: t('navigation.process'),
    items: [
      { name: t('navigation.notebooks'), href: '/notebooks', icon: Book, iconClass: 'text-teal' },
      { name: t('navigation.askAndSearch'), href: '/search', icon: Search },
      { name: t('libraryChat.navLabel'), href: '/library-chat', icon: MessagesSquare, iconClass: 'text-teal' },
      { name: t('study.navTitle'), href: '/study', icon: GraduationCap },
      { name: t('agents.navLabel'), href: '/agents', icon: Sparkles, iconClass: 'text-teal' },
      { name: t('agents.researchNavLabel'), href: '/research', icon: Telescope },
      { name: t('collab.gallery.navLabel'), href: '/gallery', icon: LayoutGrid },
    ],
  },
  {
    title: t('navigation.create'),
    items: [
      { name: t('navigation.podcasts'), href: '/podcasts', icon: Mic, iconClass: 'text-mauve' },
      { name: t('navigation.transformations'), href: '/transformations', icon: Shuffle },
      { name: t('artifacts.typesNav'), href: '/artifact-types', icon: Shapes },
      { name: t('clients.navLibrary'), href: '/library', icon: Library },
    ],
  },
  // Last: the sidebar keeps this section in view below the list.
  {
    title: t('navigation.manage'),
    items: [{ name: t('navigation.settings'), href: '/settings', icon: Settings }],
  },
]

/** Every settings page, one topic each. The names are what the docs call them. */
export const getSettingsNavigation = (t: TFunction): NavigationSection[] => [
  {
    title: t('settingsNav.you'),
    items: [
      { name: t('accounts.navAccount'), href: '/settings/account', icon: UserCircle },
      { name: t('chatFeatures.memory.navLabel'), href: '/settings/memory', icon: Brain },
    ],
  },
  {
    title: t('settingsNav.ai'),
    items: [
      { name: t('navigation.models'), href: '/settings/models', icon: Bot },
      { name: t('chatFeatures.notebookSettings.navLabel'), href: '/settings/chat', icon: MessageSquareText },
      { name: t('agents.webSearchTitle'), href: '/settings/web-search', icon: Globe, instanceAdmin: true },
      { name: t('agents.toolsTitle'), href: '/settings/tools', icon: Hammer, instanceAdmin: true },
    ],
  },
  {
    title: t('settingsNav.content'),
    items: [
      { name: t('settings.contentProcessing'), href: '/settings', icon: FileCog, instanceAdmin: true },
      { name: t('sourcesBatch.navLabel'), href: '/settings/connectors', icon: Plug, instanceAdmin: true },
      { name: t('outputs.settings.title'), href: '/settings/outputs', icon: Shapes, instanceAdmin: true },
      { name: t('voice.settings.title'), href: '/settings/voice', icon: Volume2, instanceAdmin: true },
    ],
  },
  {
    title: t('settingsNav.connections'),
    items: [
      { name: t('clients.navIntegrations'), href: '/integrations', icon: Waypoints },
      { name: t('agents.integrationsTitle'), href: '/settings/email', icon: Mail, instanceAdmin: true },
      { name: t('agents.webhooksTitle'), href: '/settings/webhooks', icon: Webhook, instanceAdmin: true },
    ],
  },
  {
    title: t('settingsNav.instance'),
    items: [
      { name: t('accounts.navUsers'), href: '/settings/users', icon: Users, adminOnly: true },
      { name: t('usage.navLabel'), href: '/usage', icon: Activity },
      { name: t('collab.analytics.navLabel'), href: '/settings/activity', icon: BarChart3, instanceAdmin: true },
      { name: t('privacy.navLabel'), href: '/privacy', icon: ShieldCheck, instanceAdmin: true },
      { name: t('backup.title'), href: '/settings/backup', icon: Database, instanceAdmin: true },
      { name: t('navigation.advanced'), href: '/advanced', icon: Wrench },
    ],
  },
]

/** Settings pages that keep their own address outside /settings. */
const SETTINGS_PATHS = ['/settings', '/integrations', '/usage', '/privacy', '/advanced']

const isUnder = (pathname: string, href: string) => pathname === href || pathname.startsWith(`${href}/`)

export const isSettingsPath = (pathname: string) => SETTINGS_PATHS.some((path) => isUnder(pathname, path))

/**
 * The entry the current page belongs to: the longest href that prefixes the
 * path, so `/settings` is not also active on `/settings/models`.
 */
export function activeHref(sections: NavigationSection[], pathname: string): string | undefined {
  return sections
    .flatMap((section) => section.items)
    .filter((item) => isUnder(pathname, item.href))
    .sort((a, b) => b.href.length - a.href.length)[0]?.href
}

/** Both navigations, with only what this account may open. */
export function useNavigation(): { main: NavigationSection[]; settings: NavigationSection[] } {
  const { t } = useTranslation()
  const { isAdmin, canManageInstance } = useAccountRole()
  const settings = getSettingsNavigation(t)
    .map((section) => ({
      ...section,
      items: section.items.filter(
        (item) => !(item.adminOnly && !isAdmin) && !(item.instanceAdmin && !canManageInstance)
      ),
    }))
    .filter((section) => section.items.length > 0)
  // The first page of Settings is instance-wide: others start at their account.
  const main = getNavigation(t).map((section) => ({
    ...section,
    items: section.items.map((item) =>
      item.href === '/settings' && !canManageInstance ? { ...item, href: '/settings/account' } : item
    ),
  }))
  return { main, settings }
}
