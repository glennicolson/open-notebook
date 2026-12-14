// Tags, collections and notebook merge (see api/routers/organization.py).
// Derived from the API schema: see src/lib/api/schema.ts.
import type { ApiRequest, ApiResponse } from '@/lib/api/schema'

export type Tag = ApiResponse<'TagResponse'>

export type TaggableType = 'notebook' | 'source' | 'note'

/** Item id -> tag names. */
export type TagAssignments = Record<string, string[]>

export type Collection = ApiResponse<'CollectionResponse'>

/** Body of POST /collections: a name is required. */
export type CreateCollectionInput = ApiRequest<'CreateCollectionRequest'>

/** Body of PUT /collections/{id}: only the fields to change. */
export type UpdateCollectionInput = ApiRequest<'UpdateCollectionRequest'>

export type MergeNotebookRequest = ApiRequest<'MergeNotebookRequest'>

export type MergeNotebookResponse = ApiResponse<'MergeNotebookResponse'>
