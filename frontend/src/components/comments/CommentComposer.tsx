'use client'

import { useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useMentionable } from '@/lib/hooks/use-comments'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { CommentPerson } from '@/lib/api/comments'
import { cn } from '@/lib/utils'

/** The `@word` being typed just before the caret, if any. */
export function mentionQueryAt(text: string, caret: number): string | null {
  const before = text.slice(0, caret)
  const match = /(^|\s)@([\w.-]{0,40})$/.exec(before)
  return match ? match[2] : null
}

/** The people still named as `@username` in the text. */
export function mentionsInText(text: string, people: CommentPerson[]): string[] {
  return people
    .filter(person => new RegExp(`(^|\\W)@${escapeRegExp(person.username)}(?![\\w.-])`).test(text))
    .map(person => person.id)
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

interface CommentComposerProps {
  notebookId: string
  placeholder: string
  submitLabel: string
  onSubmit: (body: string, mentions: string[]) => Promise<unknown>
  onCancel?: () => void
  initialBody?: string
  initialMentions?: CommentPerson[]
  pending?: boolean
  autoFocus?: boolean
}

/** A comment box with @mention suggestions of people who can see the notebook. */
export function CommentComposer({
  notebookId,
  placeholder,
  submitLabel,
  onSubmit,
  onCancel,
  initialBody = '',
  initialMentions = [],
  pending = false,
  autoFocus = false,
}: CommentComposerProps) {
  const { t } = useTranslation()
  const [body, setBody] = useState(initialBody)
  const [query, setQuery] = useState<string | null>(null)
  const [active, setActive] = useState(0)
  const [picked, setPicked] = useState<CommentPerson[]>(initialMentions)
  const ref = useRef<HTMLTextAreaElement>(null)
  const { data: people = [] } = useMentionable(notebookId, query ?? '', query !== null)
  const suggestions = useMemo(() => (query === null ? [] : people.slice(0, 8)), [people, query])

  const updateQuery = (text: string, caret: number) => {
    const next = mentionQueryAt(text, caret)
    setQuery(next)
    setActive(0)
  }

  const choose = (person: CommentPerson) => {
    const el = ref.current
    const caret = el?.selectionStart ?? body.length
    const before = body.slice(0, caret).replace(/@([\w.-]{0,40})$/, `@${person.username} `)
    const next = before + body.slice(caret)
    setBody(next)
    setPicked(prev => (prev.some(p => p.id === person.id) ? prev : [...prev, person]))
    setQuery(null)
    requestAnimationFrame(() => {
      el?.focus()
      el?.setSelectionRange(before.length, before.length)
    })
  }

  const submit = async () => {
    const text = body.trim()
    if (!text || pending) return
    try {
      await onSubmit(text, mentionsInText(text, picked))
      setBody('')
      setPicked([])
      setQuery(null)
    } catch {
      // The mutation shows the error; keep the text so nothing is lost.
    }
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (suggestions.length > 0 && query !== null) {
      if (event.key === 'ArrowDown') {
        event.preventDefault()
        setActive(i => (i + 1) % suggestions.length)
        return
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault()
        setActive(i => (i - 1 + suggestions.length) % suggestions.length)
        return
      }
      if (event.key === 'Enter' || event.key === 'Tab') {
        event.preventDefault()
        choose(suggestions[active])
        return
      }
      if (event.key === 'Escape') {
        event.preventDefault()
        setQuery(null)
        return
      }
    }
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
      event.preventDefault()
      void submit()
    }
  }

  return (
    <div className="relative space-y-2">
      <Textarea
        ref={ref}
        value={body}
        rows={2}
        autoFocus={autoFocus}
        maxLength={10000}
        placeholder={placeholder}
        aria-label={placeholder}
        onChange={event => {
          setBody(event.target.value)
          updateQuery(event.target.value, event.target.selectionStart ?? event.target.value.length)
        }}
        onKeyDown={onKeyDown}
        onBlur={() => setTimeout(() => setQuery(null), 150)}
      />
      {query !== null && (
        <div
          role="listbox"
          aria-label={t('collab.comments.mentionHint')}
          className="max-h-56 overflow-y-auto rounded-md border border-border bg-popover p-1 shadow-sm"
        >
          <p className="px-2 py-1 text-xs text-muted-foreground">{t('collab.comments.mentionHint')}</p>
          {suggestions.length === 0 ? (
            <p className="px-2 py-1.5 text-sm text-muted-foreground">{t('collab.comments.mentionNone')}</p>
          ) : (
            suggestions.map((person, index) => (
              <button
                key={person.id}
                type="button"
                role="option"
                aria-selected={index === active}
                className={cn(
                  'flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-sm',
                  index === active ? 'bg-accent text-accent-foreground' : 'hover:bg-accent/60'
                )}
                onMouseDown={event => {
                  event.preventDefault()
                  choose(person)
                }}
              >
                <span className="font-medium">{person.display_name}</span>
                <span className="text-xs text-muted-foreground">@{person.username}</span>
              </button>
            ))
          )}
        </div>
      )}
      <div className="flex justify-end gap-2">
        {onCancel && (
          <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
            {t('collab.comments.cancel')}
          </Button>
        )}
        <Button type="button" size="sm" disabled={!body.trim() || pending} onClick={() => void submit()}>
          {submitLabel}
        </Button>
      </div>
    </div>
  )
}
