import type { NextRequest } from 'next/server'
import { sseProxy } from '../../../../_sse-proxy'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// The live co-editing session of a note (ADR-043) as server-sent events.
// A route handler, not the rewrite proxy, so frames reach the browser as
// they are written instead of after the stream ends.
export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ noteId: string }> }
) {
  const { noteId } = await params
  return sseProxy(req, `/api/notes/${encodeURIComponent(noteId)}/collab/stream`, 'GET')
}
