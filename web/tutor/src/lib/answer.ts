// Parsing the tutor's answer format (agents/tutor/agent.py): bracket citations and the quiz grade.

/** Href given to PDF citations, which arrive as bare `[Book › Section, p. N]` with no link. */
export const CITE_HREF = '#cite'
const SEP = ' › '

/** True if a link's text is a citation path. */
export const isCitation = (text: string) => text.includes(SEP)

/** Rewrites bare `[A › B, p. N]` citations (not already `[...](url)` links) into `[A › B, p. N](#cite)`. */
export function linkBareCitations(md: string): string {
  // Code (fenced or inline) is matched first and left as is, so a `[a › b]` in code stays literal.
  return md.replace(/(```[\s\S]*?```|`[^`\n]*`)|\[([^[\]\n]* › [^[\]\n]*)\](?!\()/g,
    (all, code: string | undefined, cite: string) => (code ? all : `[${cite}](${CITE_HREF})`))
}

/** The short label for a citation: its last segment, which keeps any `, p. N` / `, pp. N–M` suffix. */
export function citeLabel(full: string): string {
  return full.split(SEP).at(-1)!.trim()
}

export type Grade = 0 | 1 | 2

/**
 * A reply that opens with a bold score is a quiz grade: `**1/2 — Partial.**`, `**Score: 0/2.**`, `**2/2 Got it!**`.
 * A bare `**1/2**` (a fraction in prose) or `**2/2 = 1**` isn't. Returns the score and the text without that prefix.
 */
export function parseGrade(text: string): { score: Grade | null; body: string } {
  const m = /^\s*\*\*(score\s*:\s*)?([0-2])\s*\/\s*2(\s*[—–:-]?\s*[A-Za-z][^*\n]*|\.)?\*\*[ \t]*/i.exec(text)
  if (!m || (!m[1] && !m[3])) return { score: null, body: text }
  return { score: Number(m[2]) as Grade, body: text.slice(m[0].length) }
}
