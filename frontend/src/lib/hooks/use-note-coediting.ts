'use client'

// One live co-editing session for a note (ADR-043): a Yjs document, its
// awareness (cursors) and the provider that keeps both in step with the API.
import { useEffect, useState } from 'react'
import * as Y from 'yjs'
import { Awareness } from 'y-protocols/awareness'
import { coeditingApi } from '@/lib/api/coediting'
import { NoteCollabProvider, type CollabStatus, type CollabTransport } from '@/lib/coediting/provider'
import { personColor } from '@/lib/coediting/colors'

export const TEXT_NAME = 'content'

export interface NoteCoediting {
  doc: Y.Doc
  text: Y.Text
  awareness: Awareness
  provider: NoteCollabProvider
  status: CollabStatus
  synced: boolean
}

export function noteTransport(noteId: string): CollabTransport {
  return {
    openStream: (signal) => coeditingApi.openStream(noteId, signal),
    push: (body) => coeditingApi.push(noteId, body),
    leave: (connectionId) => coeditingApi.leave(noteId, connectionId),
  }
}

export function useNoteCoediting(
  noteId: string | null,
  options: { name: string; enabled?: boolean; transport?: CollabTransport }
): NoteCoediting | null {
  const { name, enabled = true, transport } = options
  const [state, setState] = useState<{ key: string; session: NoteCoediting } | null>(null)
  const key = noteId && enabled ? noteId : null

  useEffect(() => {
    if (!key) return
    const doc = new Y.Doc()
    const text = doc.getText(TEXT_NAME)
    const awareness = new Awareness(doc)
    awareness.setLocalStateField('user', { name: '', ...personColor(doc.clientID) })
    const provider = new NoteCollabProvider(doc, awareness, transport ?? noteTransport(key))
    const publish = (status: CollabStatus, synced: boolean) =>
      setState({ key, session: { doc, text, awareness, provider, status, synced } })
    const unsubscribe = provider.onStatus(publish)
    publish(provider.status, provider.synced)
    provider.connect()
    return () => {
      unsubscribe()
      provider.destroy()
      awareness.destroy()
      doc.destroy()
    }
  }, [key, transport])

  const session = state && state.key === key ? state.session : null

  // The server replaces the name with the signed-in account's for others.
  useEffect(() => {
    if (!session) return
    const user = session.awareness.getLocalState()?.user as Record<string, unknown> | undefined
    if (user && user.name !== name) {
      session.awareness.setLocalStateField('user', { ...user, name })
    }
  }, [session, name])

  return session
}
