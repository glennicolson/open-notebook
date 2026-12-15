/**
 * What GET /api/shared/{token} answers (`SharedView` in api/models_accounts.py).
 *
 * Hand-written: the route returns a JSONResponse (for its private headers) and
 * has no response_model, so the type is not in the OpenAPI schema.
 */
export interface SharedView {
  kind: 'notebook' | 'artifact' | 'chat'
  notebook_name: string
  notebook_description?: string | null
  label: string
  notes: Array<{ id: string; title?: string | null; content?: string | null; updated?: string | null }>
  sources: Array<{ id: string; title?: string | null; url?: string | null; kind?: string | null }>
  artifacts: Array<{
    id: string
    title?: string | null
    type_name?: string | null
    format?: string | null
    renderer?: string | null
    content?: unknown
    created?: string | null
  }>
  chat_title?: string | null
  messages: Array<{ role: 'human' | 'ai'; content: string }>
  expires_at?: string | null
}
