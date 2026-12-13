import { TagAssignments } from '@/lib/types/organization'

/** True when the item carries the tag (or no tag is being filtered on). */
export function itemHasTag(
  itemId: string,
  tag: string | null | undefined,
  assignments: TagAssignments | undefined
): boolean {
  if (!tag) return true
  return assignments?.[itemId]?.includes(tag) ?? false
}

/**
 * Search results are chunks, insights or whole items; a result matches a tag
 * when the source or note it belongs to (its parent, or itself) carries it.
 */
export function filterResultsByTag<T extends { id: string; parent_id?: string | null }>(
  results: T[],
  tag: string | null | undefined,
  assignments: TagAssignments | undefined
): T[] {
  if (!tag) return results
  return results.filter(
    (result) =>
      (!!result.parent_id && itemHasTag(result.parent_id, tag, assignments)) ||
      itemHasTag(result.id, tag, assignments)
  )
}
