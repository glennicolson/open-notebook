// Hand-written to match api/library_access.py, api/routers/shared_items.py and
// api/routers/usage_analytics.py (the lead regenerates the OpenAPI types).

export type LibraryVisibility = 'private' | 'instance'

export type LibraryKind =
  | 'agents'
  | 'transformations'
  | 'artifact-types'
  | 'episode-profiles'
  | 'speaker-profiles'

/** Who owns a library item and what the caller may do with it. */
export interface LibrarySharing {
  visibility: LibraryVisibility
  owner_id: string | null
  owner_name: string | null
  is_mine: boolean
  can_edit: boolean
  can_publish: boolean
  copied_from: string | null
}

export interface LibraryCopyResponse {
  id: string
  kind: LibraryKind
  name: string
  sharing: LibrarySharing
}

/** The sharing block the API adds to agents, transformations, artifact types and profiles. */
export function sharingOf(item: unknown): LibrarySharing | null {
  if (!item || typeof item !== 'object') return null
  const sharing = (item as { sharing?: LibrarySharing | null }).sharing
  return sharing ?? null
}

/** Whether the caller may edit or delete an item (items without a sharing block: yes). */
export function canChangeItem(item: unknown): boolean {
  const sharing = sharingOf(item)
  return !sharing || sharing.can_edit
}

export interface DayCount {
  day: string
  count: number
}

export type SharedItemKind = 'share_link' | 'widget' | 'gallery'

export interface SharedItemUsage {
  kind: SharedItemKind | string
  target: string
  label: string
  detail: string
  total: number
  by_day: DayCount[]
}

export interface NotebookVisitor {
  user_id: string
  user_name: string
  visits: number
  first_at: string | null
  last_at: string | null
}

export interface NotebookUsage {
  days: number
  items: SharedItemUsage[]
  views_by_day: DayCount[]
  total_views: number
  visitors: NotebookVisitor[]
  comments_by_day: DayCount[]
  total_comments: number
  threads: number
  commenters: number
}

export interface ActivityTotals {
  views: number
  share_link_views: number
  widget_views: number
  gallery_views: number
  comments: number
  new_notebooks: number
  active_users: number
  visitors: number
}

export interface TopNotebook {
  notebook_id: string
  name: string
  views: number
  comments: number
  visitors: number
}

export interface InstanceActivity {
  days: number
  views_by_day: DayCount[]
  comments_by_day: DayCount[]
  new_notebooks_by_day: DayCount[]
  active_users_by_day: DayCount[]
  totals: ActivityTotals
  top_notebooks: TopNotebook[]
}
