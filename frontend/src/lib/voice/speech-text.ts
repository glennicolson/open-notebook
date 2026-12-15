/**
 * Turning a Markdown answer into text worth hearing, in pieces.
 *
 * Replies are spoken sentence group by sentence group: the first piece is
 * sent to text-to-speech on its own so playback starts quickly, and the
 * rest follow while it plays (ADR-040).
 */

/** Strip what should not be read aloud: citations, code, Markdown syntax. */
export function toSpeakableText(markdown: string): string {
  let text = markdown ?? ''
  // Thinking blocks some models emit
  text = text.replace(/<think>[\s\S]*?<\/think>/gi, ' ')
  // Fenced code blocks are not read out
  text = text.replace(/```[\s\S]*?```/g, ' ')
  // Citations: [source:abc], [note:x], [source_insight:y], [1], [^1]
  text = text.replace(/\[(?:source|note|source_insight|insight):[^\]]*\]/gi, '')
  text = text.replace(/\[\^?\d+\]/g, '')
  // Images go, links keep their words
  text = text.replace(/!\[[^\]]*\]\([^)]*\)/g, '')
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
  // Bare URLs are noise when spoken
  text = text.replace(/https?:\/\/\S+/g, '')
  // Inline code, emphasis, headings, quotes, list markers, tables, rules
  text = text.replace(/`([^`]*)`/g, '$1')
  text = text.replace(/(\*\*|__)(.*?)\1/g, '$2')
  text = text.replace(/(\*|_)(\S(?:.*?\S)?)\1/g, '$2')
  text = text.replace(/~~(.*?)~~/g, '$1')
  text = text.replace(/^\s{0,3}#{1,6}\s+/gm, '')
  text = text.replace(/^\s*>\s?/gm, '')
  text = text.replace(/^\s*(?:[-*+]|\d+[.)])\s+/gm, '')
  text = text.replace(/^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-*:?\s*$/gm, '')
  text = text.replace(/\|/g, ', ')
  text = text.replace(/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/gm, '')
  // Leftover HTML tags
  text = text.replace(/<[^>]+>/g, ' ')
  // A heading or list item without end punctuation still ends a sentence
  text = text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => (/[.!?:;,…]$/.test(line) ? line : `${line}.`))
    .join(' ')
  return text.replace(/\s+/g, ' ').replace(/\s+([.,!?;:])/g, '$1').trim()
}

const SENTENCE_END = /(?<=[.!?…。！？])\s+/u

/**
 * Split text into pieces of whole sentences, each at most `maxChars` long
 * (a single longer sentence is cut at a space). The first piece is kept
 * short (`firstChars`) so the first audio comes back fast.
 */
export function splitForSpeech(
  text: string,
  maxChars = 400,
  firstChars = 160,
): string[] {
  const sentences = text
    .split(SENTENCE_END)
    .map((s) => s.trim())
    .filter(Boolean)
  const pieces: string[] = []
  let current = ''
  const limit = () => (pieces.length === 0 ? firstChars : maxChars)

  const push = (piece: string) => {
    if (piece.trim()) pieces.push(piece.trim())
  }

  for (const sentence of sentences) {
    let rest = sentence
    while (rest.length > limit()) {
      if (current) {
        push(current)
        current = ''
        continue
      }
      const max = limit()
      let cut = rest.lastIndexOf(' ', max)
      if (cut < max / 2) cut = max
      push(rest.slice(0, cut))
      rest = rest.slice(cut).trim()
    }
    if (!rest) continue
    if (!current) {
      current = rest
    } else if (current.length + 1 + rest.length <= limit()) {
      current = `${current} ${rest}`
    } else {
      push(current)
      current = rest
    }
  }
  push(current)
  return pieces
}
