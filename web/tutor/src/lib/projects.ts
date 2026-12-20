import type { SupabaseClient } from '@supabase/supabase-js'
import { oneLine } from './chats'
import type { Source } from './kb'
import { filePath, userId } from './uploads'
import { limitMessage, parseLimit, parseUsage, type Usage } from './limits'

export const NAME_MAX = 80
const tutor = (sb: SupabaseClient) => sb.schema('tutor')

type Result<T> = { data: T | null; error: { message: string } | null }
export function must<T>({ data, error }: Result<T>): T {
  if (error) throw new Error(oneLine(error.message))
  return data as T
}

/** The starter templates the user can start from, by slug (§3.1 Flow C). */
export const TEMPLATE_NAMES: Record<string, string> = {
  'agentic-system-design': 'Agentic System Design',
  'ai-engineering': 'AI Engineering',
}
export const templateName = (slug: string) =>
  TEMPLATE_NAMES[slug] ?? slug.split('-').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ')

export async function myUsage(sb: SupabaseClient): Promise<Usage> {
  return parseUsage(must(await tutor(sb).rpc('my_usage')))
}

export async function listSources(sb: SupabaseClient, projectId: string): Promise<Source[]> {
  return must(await tutor(sb).from('sources')
    .select('id, project_id, name, kind, origin, status, byte_size, db_bytes, hidden_at, meta, template_source_id, created_at')
    .eq('project_id', projectId))
}

export async function hideSource(sb: SupabaseClient, id: string): Promise<void> {
  must(await tutor(sb).rpc('hide_source', { source: id }))
}

export async function restoreStarterSources(sb: SupabaseClient, projectId: string): Promise<number> {
  return must(await tutor(sb).rpc('restore_starter_sources', { project: projectId })) as number
}

/** The user's copy of a template: a new one, or the existing copy if they have it. */
export async function startFromTemplate(sb: SupabaseClient, slug: string): Promise<string> {
  return must(await tutor(sb).rpc('start_from_template', { slug })) as string
}

export function checkName(name: string): string {
  const clean = name.trim()
  if (!clean) throw new Error('Name is empty')
  if (clean.length > NAME_MAX) throw new Error(`Name is longer than ${NAME_MAX} characters`)
  return clean
}

/** A new project (§3.1 Flow C), using one of the monthly allowance. A used-up allowance comes back as a 200 reply
 * with the limit body, and throws its one message. */
export async function createProject(sb: SupabaseClient, name: string): Promise<string> {
  const out = must(await tutor(sb).rpc('create_project', { project_name: checkName(name) })) as { id?: unknown } | null
  const hit = parseLimit(429, out)
  if (hit) throw new Error(limitMessage(hit))
  if (typeof out?.id !== 'string') throw new Error('create_project reply is malformed')
  return out.id
}

export async function renameProject(sb: SupabaseClient, id: string, name: string): Promise<void> {
  must(await tutor(sb).from('projects').update({ name: checkName(name) }).eq('id', id))
}

/** Deletes the project (its chats, sources and passages go with it), then the files of its own PDFs in Storage
 * (§3.1 Flow C). A file left behind is only logged: the daily clean-up removes it. */
export async function deleteProject(sb: SupabaseClient, id: string): Promise<void> {
  const own = must(await tutor(sb).from('sources').select('id, kind, origin').eq('project_id', id)
    .is('template_source_id', null)) as Source[] | null ?? []
  const uid = own.length ? await userId(sb) : ''
  const files = own.flatMap((s) => filePath(s, uid) ?? [])
  must(await tutor(sb).from('projects').delete().eq('id', id))
  if (!files.length) return
  const { error } = await sb.storage.from('kb-files').remove(files)
  if (error) console.warn(`removing ${files.length} files failed: ${error.message}`)
}

/** What deleting a project takes with it, counted from the rows this user can read. */
export async function projectCounts(sb: SupabaseClient, id: string): Promise<{ chats: number; sources: number }> {
  const [chats, sources] = await Promise.all(['chats', 'sources'].map(async (t) =>
    (must(await tutor(sb).from(t).select('id').eq('project_id', id)) as unknown[]).length))
  return { chats, sources }
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`
export const deleteSummary = ({ chats, sources }: { chats: number; sources: number }) =>
  `Deletes ${plural(chats, 'chat')}, ${plural(sources, 'source')} and quiz history.`

/** Asks for the caller's account to be deleted; the daily clean-up job deletes it (design doc §4.5, §4.7). */
export async function deleteMyAccount(sb: SupabaseClient): Promise<void> {
  must(await tutor(sb).rpc('delete_my_account'))
}
