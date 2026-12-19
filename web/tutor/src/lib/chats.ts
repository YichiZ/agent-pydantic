import type { SupabaseClient } from '@supabase/supabase-js'

export const TITLE_MAX = 60

export type Project = { id: string; name: string }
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

export async function listProjects(sb: SupabaseClient): Promise<Project[]> {
  return must(await tutor(sb).from('projects').select('id, name').order('name', { ascending: true }))
}

export async function listChats(sb: SupabaseClient, projectId: string): Promise<Chat[]> {
  return must(await tutor(sb).from('chats').select('id, title, updated_at')
    .eq('project_id', projectId).order('updated_at', { ascending: false }))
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
