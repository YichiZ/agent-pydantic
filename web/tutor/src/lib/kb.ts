import { size } from './limits'

/** A `tutor.sources` row as the browser reads it. `template_source_id` set: a starter row copied from a template. */
export type Source = {
  id: string; project_id: string; name: string; kind: 'web' | 'pdf'; origin: string | null; status: string
  byte_size: number | null; db_bytes: number | null; hidden_at: string | null
  meta: {
    collection?: string; sort_order?: number; passages?: number; error?: string; parse_mode?: string; indexed_at?: string
  } | null
  template_source_id: string | null; created_at: string
}

export const isStarter = (s: Source) => s.template_source_id !== null

export function domainOf(url: string | null): string {
  try { return new URL(url ?? '').hostname.replace(/^www\./, '') } catch { return '' }
}

/** What the Knowledge Base shows (§3.3): the user's own rows newest first, then the starter rows in course order.
 * Hidden rows are left out; `hidden` counts the hidden starter rows, for Restore. */
export function groupSources(sources: Source[], filter: string) {
  const q = filter.trim().toLowerCase()
  const shown = sources.filter((s) => !s.hidden_at
    && (!q || s.name.toLowerCase().includes(q) || domainOf(s.origin).includes(q)))
  const order = (s: Source) => s.meta?.sort_order ?? Number.MAX_SAFE_INTEGER
  return {
    added: shown.filter((s) => !isStarter(s)).toSorted((a, b) => b.created_at.localeCompare(a.created_at)),
    starter: shown.filter(isStarter).toSorted((a, b) => order(a) - order(b) || a.name.localeCompare(b.name)),
    hidden: sources.filter((s) => isStarter(s) && s.hidden_at).length,
  }
}

const STATUS: Record<string, string> = { ready: 'Ready', pending: 'Pending', indexing: 'Indexing…', failed: 'Failed' }
export const sourceStatus = (s: Source): string => STATUS[s.status] ?? s.status

/** A row's quiet line: where it is from, and once ready how much of it is searchable. */
export function sourceFacts(s: Source): string[] {
  const from = s.kind === 'web' ? domainOf(s.origin) : s.byte_size ? `${size(s.byte_size)} PDF` : 'PDF'
  const n = s.meta?.passages
  const ready = s.status === 'ready'
  return [
    from,
    ready && typeof n === 'number' ? plural(n, 'passage') : '',
    ready && s.db_bytes ? `${size(s.db_bytes)} of text` : '',
  ].filter(Boolean)
}

/** When the row was last indexed: `meta.indexed_at` once indexing has run, else when it was added. */
export const indexedAt = (s: Source) => s.meta?.indexed_at ?? s.created_at

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** "11 lessons", "1 PDF · 2 added": the visible sources, by kind. */
export function kbCounts(sources: Source[]): string {
  const shown = sources.filter((s) => !s.hidden_at)
  const starter = shown.filter(isStarter)
  const parts = [
    [starter.filter((s) => s.kind === 'web').length, 'lesson'],
    [starter.filter((s) => s.kind === 'pdf').length, 'PDF'],
  ].filter(([n]) => n).map(([n, w]) => plural(n as number, w as string))
  const added = shown.length - starter.length
  if (added) parts.push(`${added} added`)
  return parts.join(' · ') || 'No sources yet'
}
