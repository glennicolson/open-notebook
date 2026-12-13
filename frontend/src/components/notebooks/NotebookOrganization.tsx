'use client'

import { useCallback, useState } from 'react'
import { FolderTree, Upload } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { TagFilter } from '@/components/tags/TagFilter'
import { ImportNotebookDialog } from '@/components/notebooks/ImportNotebookDialog'
import { ManageCollectionsDialog } from '@/components/notebooks/ManageCollectionsDialog'
import { useCollections } from '@/lib/hooks/use-collections'
import { useTagAssignments } from '@/lib/hooks/use-tags'
import { useTranslation } from '@/lib/hooks/use-translation'
import { itemHasTag } from '@/lib/utils/tag-filter'

// Radix Select has no empty value; this stands for "no filter".
const ALL = '__all__'

/**
 * Everything the notebooks page adds for organizing: the tag and collection
 * filters (with the predicate they imply), the "Manage collections" and
 * "Import notebook" buttons, and their dialogs.
 */
export function useNotebookOrganization() {
  const { t } = useTranslation()
  const [tag, setTag] = useState<string | null>(null)
  const [collectionId, setCollectionId] = useState<string | null>(null)
  const [collectionsOpen, setCollectionsOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const { data: assignments } = useTagAssignments('notebook')
  const { data: collections } = useCollections()

  // A collection deleted while selected no longer filters anything.
  const collection = collections?.find((c) => c.id === collectionId) ?? null

  const matches = useCallback(
    (notebook: { id: string }) =>
      itemHasTag(notebook.id, tag, assignments) &&
      (!collection || collection.notebook_ids.includes(notebook.id)),
    [tag, assignments, collection]
  )

  const filters = (
    <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
      <TagFilter value={tag} onChange={setTag} />
      {collections && collections.length > 0 && (
        <Select
          value={collection?.id ?? ALL}
          onValueChange={(next) => setCollectionId(next === ALL ? null : next)}
        >
          <SelectTrigger className="w-full sm:w-52" aria-label={t('organization.filterByCollection')}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>{t('organization.allCollections')}</SelectItem>
            {collections.map((c) => (
              <SelectItem key={c.id} value={c.id}>
                {c.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      <Button variant="outline" onClick={() => setCollectionsOpen(true)}>
        <FolderTree className="h-4 w-4 mr-2" aria-hidden />
        {t('organization.manageCollections')}
      </Button>
      <Button variant="outline" onClick={() => setImportOpen(true)}>
        <Upload className="h-4 w-4 mr-2" aria-hidden />
        {t('portability.importNotebook')}
      </Button>
    </div>
  )

  const dialogs = (
    <>
      <ManageCollectionsDialog open={collectionsOpen} onOpenChange={setCollectionsOpen} />
      <ImportNotebookDialog open={importOpen} onOpenChange={setImportOpen} />
    </>
  )

  return {
    /** Filter controls and the two action buttons, as one toolbar row. */
    filters,
    dialogs,
    /** True for notebooks that pass the tag and collection filters. */
    matches,
    isFiltering: tag !== null || collection !== null,
  }
}
