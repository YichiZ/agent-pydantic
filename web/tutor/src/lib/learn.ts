import type { SupabaseClient } from '@supabase/supabase-js'
import { listMessages, oneLine } from './chats'

/** Learn: a tutoring session on one chapter. It is a chat of kind 'learn'; the tutor keeps the skill map in the
 * conversation, so the app knows only which chapters have a session. */
export type Chapter = {
  source_id: string; source: string; kind: 'pdf' | 'web'; collection: string | null; sort_order: number | null
  chapter: string | null; words: number
  session: null | { chat_id: string; updated_at: string }
}
export const START_TEXT = "Let's begin."

export const chapterTitle = (c: Chapter) => c.chapter ?? c.source
export const chapterKey = (c: Chapter) => `${c.source_id}\u0000${c.chapter ?? ''}`

/** Groups in list order: a book's chapters under its name, whole sources by collection, the user's own ones (no
 * collection) under "Added by you". */
export function groupChapters(rows: Chapter[]): { title: string; rows: Chapter[] }[] {
  const groups = new Map<string, Chapter[]>()
  for (const r of rows) {
    const title = r.chapter ? r.source : r.collection ?? 'Added by you'
    groups.set(title, [...(groups.get(title) ?? []), r])
  }
  return [...groups].map(([title, rows]) => ({ title, rows }))
}

/** What to open next: the session used last, else the first chapter; null with no chapters. */
export function suggestChapter(rows: Chapter[]): Chapter | null {
  const started = rows.filter((r) => r.session)
    .toSorted((a, b) => b.session!.updated_at.localeCompare(a.session!.updated_at))
  return started[0] ?? rows[0] ?? null
}

type Result<T> = { data: T | null; error: { message: string } | null }
function must<T>({ data, error }: Result<T>): T {
  if (error) throw new Error(oneLine(error.message))
  return data as T
}
const tutor = (sb: SupabaseClient) => sb.schema('tutor')

export async function listChapters(sb: SupabaseClient, projectId: string): Promise<Chapter[]> {
  return must(await tutor(sb).rpc('learn_chapters', { project: projectId })) ?? []
}

/** The chapter's session chat id; an existing session comes back as is. */
export async function startLearn(sb: SupabaseClient, sourceId: string, chapter: string | null): Promise<string> {
  return must(await tutor(sb).rpc('start_learn_session', { source: sourceId, chapter }))
}

/** `started`: it has messages (a new or started-over one has none). */
export type LearnChat = { id: string; title: string; isLearn: boolean; started: boolean }

export async function getLearnChat(sb: SupabaseClient, chatId: string): Promise<LearnChat> {
  const [row, rows] = await Promise.all([
    tutor(sb).from('chats').select('id,title,kind').eq('id', chatId).single()
      .then((r) => must(r as Result<{ id: string; title: string; kind: string }>)),
    listMessages(sb, chatId),
  ])
  return { id: row.id, title: row.title, isLearn: row.kind === 'learn', started: rows.length > 0 }
}
