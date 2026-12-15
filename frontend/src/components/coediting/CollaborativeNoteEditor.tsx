'use client'

// A note's text edited live with everyone else who has it open (ADR-043):
// CodeMirror bound to the session's Yjs text, other people's cursors and
// selections drawn with their names.
import { useEffect, useRef, useState } from 'react'
import { EditorView, basicSetup } from 'codemirror'
import { EditorState } from '@codemirror/state'
import { markdown } from '@codemirror/lang-markdown'
import { yCollab } from 'y-codemirror.next'
import * as Y from 'yjs'
import { Users, WifiOff } from 'lucide-react'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { NoteCoediting } from '@/lib/hooks/use-note-coediting'
import { cn } from '@/lib/utils'
import { initials } from '@/lib/coediting/colors'

interface Peer {
  clientId: number
  name: string
  color: string
}

function peersOf(session: NoteCoediting): Peer[] {
  const mine = session.doc.clientID
  const out: Peer[] = []
  session.awareness.getStates().forEach((state, clientId) => {
    const user = (state as { user?: { name?: string; color?: string } }).user
    if (clientId === mine || !user?.name) return
    out.push({ clientId, name: user.name, color: user.color || 'var(--chart-1)' })
  })
  return out
}

export function CollaborativeEditorPeers({ session }: { session: NoteCoediting }) {
  const { t } = useTranslation()
  const [peers, setPeers] = useState<Peer[]>(() => peersOf(session))
  useEffect(() => {
    const refresh = () => setPeers(peersOf(session))
    refresh()
    session.awareness.on('change', refresh)
    return () => session.awareness.off('change', refresh)
  }, [session])

  if (session.status === 'offline') {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-warn" role="status">
        <WifiOff className="h-3.5 w-3.5" aria-hidden />
        {t('collab.coediting.reconnecting')}
      </span>
    )
  }
  return (
    <div className="flex items-center gap-2" data-testid="coediting-peers">
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground" role="status">
        <Users className="h-3.5 w-3.5" aria-hidden />
        {peers.length === 0
          ? t('collab.coediting.onlyYou')
          : t('collab.coediting.editingWith', { count: peers.length })}
      </span>
      <div className="flex -space-x-1.5">
        {peers.slice(0, 6).map((peer) => (
          <span
            key={peer.clientId}
            title={peer.name}
            aria-label={peer.name}
            className="inline-flex h-6 w-6 items-center justify-center rounded-full border-2 border-background text-[10px] font-semibold text-primary-foreground"
            style={{ backgroundColor: peer.color }}
          >
            {initials(peer.name)}
          </span>
        ))}
      </div>
    </div>
  )
}

interface CollaborativeNoteEditorProps {
  session: NoteCoediting
  onTextChange?: (text: string) => void
  placeholder?: string
  className?: string
}

export function CollaborativeNoteEditor({
  session,
  onTextChange,
  className,
}: CollaborativeNoteEditorProps) {
  const { t } = useTranslation()
  const host = useRef<HTMLDivElement>(null)
  const onTextChangeRef = useRef(onTextChange)
  useEffect(() => {
    onTextChangeRef.current = onTextChange
  }, [onTextChange])

  const ready = session.synced
  const label = t('collab.coediting.editorLabel')

  useEffect(() => {
    if (!ready || !host.current) return
    const { text, awareness } = session
    const undoManager = new Y.UndoManager(text)
    const view = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: text.toString(),
        extensions: [
          basicSetup,
          markdown(),
          EditorView.lineWrapping,
          EditorView.contentAttributes.of({
            'aria-label': label,
            'data-testid': 'coediting-editor',
          }),
          yCollab(text, awareness, { undoManager }),
        ],
      }),
    })
    const report = () => onTextChangeRef.current?.(text.toString())
    text.observe(report)
    report()
    return () => {
      text.unobserve(report)
      view.destroy()
      undoManager.destroy()
    }
  }, [ready, session, label])

  if (!ready) {
    return (
      <div className={cn('flex items-center justify-center py-10', className)}>
        <span className="text-sm text-muted-foreground" role="status">
          {session.status === 'offline'
            ? t('collab.coediting.reconnecting')
            : t('collab.coediting.connecting')}
        </span>
      </div>
    )
  }
  return (
    <div
      ref={host}
      className={cn(
        'coediting-editor min-h-[420px] text-sm [&_.cm-editor]:min-h-[420px] [&_.cm-editor]:outline-none [&_.cm-scroller]:font-mono',
        className
      )}
    />
  )
}
