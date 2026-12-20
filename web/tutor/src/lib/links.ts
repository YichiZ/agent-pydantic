import type { SupabaseClient } from '@supabase/supabase-js'
import { isStarter, type Source } from './kb'
import { left, type Usage } from './limits'
import { must } from './projects'
import { addThenIndex, indexSources, noKbSpace, SOURCE_NAME_MAX, type UploadDeps, type UploadPatch } from './uploads'

/** User links (design doc §3.4, §5.3): one https URL per line, checked here only to answer sooner; the database and
 * the indexer check again. */
export const URL_MAX = 2048

export type LinkCheck = { url: string; error?: string }

/** The URL as compared for duplicates: lower-case host (URL does that), no #fragment, no trailing slash. */
export function normalizeLink(url: string): string {
  const u = new URL(url)
  u.hash = ''
  return u.href.replace(/\/$/, '')
}

/** What tutor-index's fetch would refuse (_shared/fetch.ts's first checks), or undefined. */
function refuse(url: string): string | undefined {
  if (url.length > URL_MAX) return 'This link is too long.'
  if (/\s/.test(url)) return "This doesn't look like a valid link."
  let u: URL
  try { u = new URL(url) } catch { return "This doesn't look like a valid link." }
  if (u.protocol !== 'https:') return 'Only https:// links can be added.'
  if (u.username || u.password) return "Links with a user name or password can't be added."
  if (u.port && u.port !== '443') return 'Only links on the standard https port (443) can be added.'
  if (!u.hostname) return "This doesn't look like a valid link."
  return undefined
}

/** One check per non-blank line of the Links box: refused, listed twice, already in the project, or no space left. */
export function checkLinks(text: string, sources: Source[], usage: Usage | null): LinkCheck[] {
  const have = new Set(sources.filter((s) => s.kind === 'web' && !isStarter(s) && s.origin)
    .flatMap((s) => { try { return [normalizeLink(s.origin!)] } catch { return [] } }))
  const seen = new Set<string>()
  return text.split('\n').map((l) => l.trim()).filter(Boolean).map((url) => {
    const bad = refuse(url)
    if (bad) return { url, error: bad }
    const key = normalizeLink(url)
    if (seen.has(key)) return { url, error: 'This link is listed twice.' }
    seen.add(key)
    if (have.has(key)) return { url, error: 'This link is already in this project.' }
    if (usage && left(usage.kb_bytes) <= 0) return { url, error: noKbSpace(usage.kb_bytes) }
    return { url }
  })
}

/** The row's name until the indexer names it after the page title: the URL without https:// or a trailing slash. */
export const linkName = (url: string) => url.replace(/^https:\/\//i, '').replace(/\/$/, '').slice(0, SOURCE_NAME_MAX)

export type LinkDeps = { insert: (url: string) => Promise<string>; index: UploadDeps['index'] }
export type LinkItem = { key: string; url: string; sourceId?: string }

/** Add & Index for links: insert each row (no upload: the indexer fetches the page), then one tutor-index call. */
export const addLinks = (items: LinkItem[], deps: LinkDeps, report: (key: string, p: UploadPatch) => void) =>
  addThenIndex(items, (it) => deps.insert(it.url), deps.index, report)

export function linkDeps(sb: SupabaseClient, projectId: string): LinkDeps {
  return {
    insert: async (url) => (must(await sb.schema('tutor').from('sources')
      .insert({ project_id: projectId, name: linkName(url), kind: 'web', origin: url, byte_size: 0 })
      .select('id').single()) as { id: string }).id,
    index: (ids) => indexSources(sb, ids),
  }
}
