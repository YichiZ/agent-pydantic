import type { SupabaseClient } from '@supabase/supabase-js'

export const TITLE_MAX = 60

export type Project = {
  id: string; name: string; template_id?: string | null; starter_prompts?: string[]; created_at?: string
}
export type Chat = { id: string; title: string; updated_at: string }
export type Message = { ord: number; role: 'user' | 'assistant'; text: string }

type Result<T> = { data: T | null; error: { message: string } | null }

export function oneLine(message: string): string {
  return message.replace(/\s+/g, ' ').trim()
}

function must<T>({ data, error }: Result<T>): T {
  if (error) throw new Error(oneLine(error.message))
  return data as T
}

/** First question as a title: whitespace collapsed, cut at a word boundary to at most 60 characters with the "…". */
export function chatTitle(text: string): string {
  const clean = oneLine(text)
  if (clean.length <= TITLE_MAX) return clean
  // Body ≤ TITLE_MAX - 1 so the title, "…" included, still passes renameChat.
  const space = clean.slice(0, TITLE_MAX).lastIndexOf(' ')
  return (space > 0 ? clean.slice(0, space) : clean.slice(0, TITLE_MAX - 1)) + '…'
}

const tutor = (sb: SupabaseClient) => sb.schema('tutor')

/** Records the visit and seeds the user's starter project on first use; idempotent (design doc §4.6). */
export async function ensureStarterProjects(sb: SupabaseClient): Promise<void> {
  must(await tutor(sb).rpc('ensure_starter_projects'))
}

export async function listProjects(sb: SupabaseClient): Promise<Project[]> {
  return must(await tutor(sb).from('projects').select('id, name, template_id, starter_prompts, created_at').order('name', { ascending: true }))
}

/** The chat list under Today, Yesterday, Previous 7 days and Older (local calendar days), empty groups left out. */
export function groupChats(chats: Chat[], now = new Date()): { label: string; chats: Chat[] }[] {
  const midnight = (daysAgo: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate() - daysAgo).getTime()
  const groups = [
    { label: 'Today', from: midnight(0) }, { label: 'Yesterday', from: midnight(1) },
    { label: 'Previous 7 days', from: midnight(7) }, { label: 'Older', from: -Infinity },
  ]
  const labelOf = (c: Chat) => groups.find((g) => new Date(c.updated_at).getTime() >= g.from)?.label ?? 'Older'
  return groups.map(({ label }) => ({ label, chats: chats.filter((c) => labelOf(c) === label) }))
    .filter((g) => g.chats.length > 0)
}

/** The Chats thread list: plain chats only (Learn sessions are listed on Learn). */
export async function listChats(sb: SupabaseClient, projectId: string): Promise<Chat[]> {
  return must(await tutor(sb).from('chats').select('id, title, updated_at')
    .eq('project_id', projectId).eq('kind', 'chat').order('updated_at', { ascending: false }))
}

export async function createChat(sb: SupabaseClient, projectId: string, userId: string, title: string): Promise<Chat> {
  return must(await tutor(sb).from('chats')
    .insert({ project_id: projectId, user_id: userId, title, history: [] })
    .select('id, title, updated_at').single())
}

export async function renameChat(sb: SupabaseClient, id: string, title: string): Promise<void> {
  const clean = title.trim()
  if (!clean) throw new Error('Title is empty')
  if (clean.length > TITLE_MAX) throw new Error(`Title is longer than ${TITLE_MAX} characters`)
  must(await tutor(sb).from('chats').update({ title: clean }).eq('id', id))
}

export async function deleteChat(sb: SupabaseClient, id: string): Promise<void> {
  must(await tutor(sb).from('chats').delete().eq('id', id))
}

export async function listMessages(sb: SupabaseClient, chatId: string): Promise<Message[]> {
  return must(await tutor(sb).from('chat_messages').select('ord, role, text')
    .eq('chat_id', chatId).order('ord', { ascending: true }))
}

export type TurnMode = 'answer' | 'quiz_question' | 'quiz_grade'
/** `chats.turn_state`: what the latest reply offers (chips, or an open quiz question). `{}` on old chats. */
export type TurnState = {
  mode?: TurnMode; suggestions?: string[]; quizSection?: string | null; hintUsed?: boolean
  /** The open quiz question's chat_messages ord; missing on chats saved before it was stored. */
  questionOrd?: number
}

const MODES: readonly unknown[] = ['answer', 'quiz_question', 'quiz_grade']

/** Reads a stored or returned turn state field by field; anything of the wrong type is dropped. */
export function parseTurnState(raw: unknown): TurnState {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
  const r = raw as Record<string, unknown>
  const out: TurnState = {}
  if (MODES.includes(r.mode)) out.mode = r.mode as TurnMode
  if (Array.isArray(r.suggestions)) out.suggestions = r.suggestions.filter((s): s is string => typeof s === 'string')
  if (typeof r.quiz_section === 'string' || r.quiz_section === null) out.quizSection = r.quiz_section
  if (typeof r.hint_used === 'boolean') out.hintUsed = r.hint_used
  if (typeof r.question_ord === 'number') out.questionOrd = r.question_ord
  return out
}

export async function getTurnState(sb: SupabaseClient, chatId: string): Promise<TurnState> {
  const row = must(await tutor(sb).from('chats').select('turn_state').eq('id', chatId).single()) as { turn_state?: unknown }
  return parseTurnState(row?.turn_state)
}

/** What the server writes for the Hint button (TurnActions shows it while the turn is in flight). */
export const HINT_TEXT = 'Give me a hint.'

/** The open quiz question's message: the one the server stored (`question_ord`), so follow-ups and hints never take
 * the quiz look. Old chats without it: the latest reply, skipping back over Hint turns. */
export function quizQuestionOrd(rows: Message[], stored?: number): number | null {
  if (stored !== undefined) return stored
  let i = rows.length - 1
  while (i >= 2 && rows[i].role === 'assistant' && rows[i - 1].role === 'user' && rows[i - 1].text === HINT_TEXT) i -= 2
  return rows[i]?.role === 'assistant' ? rows[i].ord : null
}
