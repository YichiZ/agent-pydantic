import { describe, expect, it } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import {
  chatTitle, createChat, deleteChat, ensureStarterProjects, getTurnState, groupChats, listChats, listMessages, listProjects, parseTurnState, renameChat,
} from './chats'

type Call = [string, ...unknown[]]

// A fake supabase client: records every builder call and resolves to `result` when awaited.
function fakeClient(result: { data: unknown; error: { message: string } | null }) {
  const calls: Call[] = []
  const chain: Record<string, unknown> = {}
  for (const name of ['from', 'select', 'insert', 'update', 'delete', 'eq', 'order', 'single', 'rpc']) {
    chain[name] = (...args: unknown[]) => { calls.push([name, ...args]); return chain }
  }
  chain.then = (resolve: (v: unknown) => unknown) => resolve(result)
  const client = { schema: (s: string) => { calls.push(['schema', s]); return chain } }
  return { client: client as unknown as SupabaseClient, calls }
}

describe('groupChats', () => {
  const now = new Date(2026, 2, 10, 9, 30)  // local time, as are the days below
  const chat = (id: string, y: number, month: number, day: number, h = 0, m = 0, s = 0) =>
    ({ id, title: id, updated_at: new Date(y, month, day, h, m, s).toISOString() })
  const ids = (chats: ReturnType<typeof chat>[]) => groupChats(chats, now).map((g) => [g.label, g.chats.map((c) => c.id)])

  it('splits at local midnight, keeping the order within a group', () => {
    expect(ids([
      chat('future', 2026, 2, 11), chat('midnight', 2026, 2, 10), chat('last-minute', 2026, 2, 9, 23, 59, 59),
      chat('yesterday-start', 2026, 2, 9), chat('two-days', 2026, 2, 8, 23, 59, 59), chat('seven-days', 2026, 2, 3),
      chat('eight-days', 2026, 2, 2, 23, 59, 59), chat('last-year', 2025, 11, 31),
    ])).toEqual([
      ['Today', ['future', 'midnight']], ['Yesterday', ['last-minute', 'yesterday-start']],
      ['Previous 7 days', ['two-days', 'seven-days']], ['Older', ['eight-days', 'last-year']],
    ])
  })

  it('leaves empty groups out', () => {
    expect(ids([])).toEqual([])
    expect(ids([chat('old', 2020, 0, 1)])).toEqual([['Older', ['old']]])
  })
})

describe('chatTitle', () => {
  it('keeps short text', () => {
    expect(chatTitle('How does reranking work?')).toBe('How does reranking work?')
  })
  it('collapses whitespace', () => {
    expect(chatTitle('  How   does\n\treranking   work? ')).toBe('How does reranking work?')
  })
  it('keeps exactly 60 characters', () => {
    const text = 'a'.repeat(60)
    expect(chatTitle(text)).toBe(text)
  })
  it('cuts long text at a word boundary so the title with its ellipsis is at most 60 characters', () => {
    const text = 'Why would a retrieval system add a reranker after the first vector search step at all?'
    const title = chatTitle(text)
    expect(title.endsWith('…')).toBe(true)
    const body = title.slice(0, -1)
    expect(title.length).toBeLessThanOrEqual(60)
    expect(text.startsWith(body)).toBe(true)
    expect(text[body.length]).toBe(' ')
    expect(body).toBe('Why would a retrieval system add a reranker after the first')
  })
  it('hard-cuts a single long word', () => {
    expect(chatTitle('x'.repeat(80))).toBe('x'.repeat(59) + '…')
  })
  it('drops a 60-character body that would make a 61-character title', () => {
    // Words end exactly at index 60; keeping them plus "…" would be 61 characters.
    expect(chatTitle('y'.repeat(30) + ' ' + 'z'.repeat(29) + ' tail')).toBe('y'.repeat(30) + '…')
  })
  it('produces titles that renameChat accepts unchanged', async () => {
    const { client, calls } = fakeClient({ data: null, error: null })
    for (const text of ['x'.repeat(80), 'word '.repeat(30), 'a'.repeat(59) + ' bcdef']) {
      const title = chatTitle(text)
      expect(title.length).toBeLessThanOrEqual(60)
      await renameChat(client, 'c1', title)
      expect(calls).toContainEqual(['update', { title }])
    }
  })
})

describe('listChats', () => {
  it('reads the project chats from the tutor schema, newest first, without history', async () => {
    const rows = [{ id: 'c2', title: 'B', updated_at: '2026-12-02' }, { id: 'c1', title: 'A', updated_at: '2026-12-01' }]
    const { client, calls } = fakeClient({ data: rows, error: null })
    expect(await listChats(client, 'p1')).toEqual(rows)
    expect(calls).toContainEqual(['schema', 'tutor'])
    expect(calls).toContainEqual(['from', 'chats'])
    expect(calls).toContainEqual(['eq', 'project_id', 'p1'])
    expect(calls).toContainEqual(['eq', 'kind', 'chat'])
    expect(calls).toContainEqual(['order', 'updated_at', { ascending: false }])
    const select = calls.find((c) => c[0] === 'select')!
    expect(String(select[1])).not.toContain('history')
  })
  it('throws a one-line error', async () => {
    const { client } = fakeClient({ data: null, error: { message: 'permission denied\nfor table chats' } })
    await expect(listChats(client, 'p1')).rejects.toThrow('permission denied for table chats')
  })
})

describe('chat writes', () => {
  it('creates a chat owned by the user with empty history', async () => {
    const { client, calls } = fakeClient({ data: { id: 'c1', title: 'T' }, error: null })
    expect(await createChat(client, 'p1', 'u1', 'T')).toEqual({ id: 'c1', title: 'T' })
    expect(calls).toContainEqual(['insert', { project_id: 'p1', user_id: 'u1', title: 'T', history: [] }])
  })
  it('renames with a trimmed title and rejects empty or long titles', async () => {
    const { client, calls } = fakeClient({ data: null, error: null })
    await renameChat(client, 'c1', '  New name ')
    expect(calls).toContainEqual(['update', { title: 'New name' }])
    expect(calls).toContainEqual(['eq', 'id', 'c1'])
    await expect(renameChat(client, 'c1', '   ')).rejects.toThrow('Title is empty')
    await expect(renameChat(client, 'c1', 'x'.repeat(61))).rejects.toThrow('60')
  })
  it('deletes by id', async () => {
    const { client, calls } = fakeClient({ data: null, error: null })
    await deleteChat(client, 'c1')
    expect(calls).toContainEqual(['delete'])
    expect(calls).toContainEqual(['eq', 'id', 'c1'])
  })
})

describe('reads', () => {
  it('lists messages of a chat in order from chat_messages', async () => {
    const rows = [{ ord: 1, role: 'user', text: 'Hi' }]
    const { client, calls } = fakeClient({ data: rows, error: null })
    expect(await listMessages(client, 'c1')).toEqual(rows)
    expect(calls).toContainEqual(['from', 'chat_messages'])
    expect(calls).toContainEqual(['eq', 'chat_id', 'c1'])
    expect(calls).toContainEqual(['order', 'ord', { ascending: true }])
  })
  it('lists projects by name', async () => {
    const { client, calls } = fakeClient({ data: [{ id: 'p1', name: 'A' }], error: null })
    expect(await listProjects(client)).toEqual([{ id: 'p1', name: 'A' }])
    expect(calls).toContainEqual(['from', 'projects'])
    expect(calls).toContainEqual(['order', 'name', { ascending: true }])
  })
})

describe('ensureStarterProjects', () => {
  it('calls tutor.ensure_starter_projects with no arguments', async () => {
    const { client, calls } = fakeClient({ data: null, error: null })
    await ensureStarterProjects(client)
    expect(calls).toEqual([['schema', 'tutor'], ['rpc', 'ensure_starter_projects']])
  })
  it('throws the error on one line', async () => {
    const { client } = fakeClient({ data: null, error: { message: 'permission\n denied' } })
    await expect(ensureStarterProjects(client)).rejects.toThrow('permission denied')
  })
})

describe('parseTurnState', () => {
  it('reads a full turn state into camelCase', () => {
    expect(parseTurnState({ mode: 'quiz_question', suggestions: [], quiz_section: 'Caching › Writes', hint_used: true,
      question_ord: 4 }))
      .toEqual({ mode: 'quiz_question', suggestions: [], quizSection: 'Caching › Writes', hintUsed: true, questionOrd: 4 })
  })

  it.each([null, undefined, 'answer', 3, [], { mode: 7 }])('%j → {} (old chats, unknown shapes)', (raw) => {
    expect(parseTurnState(raw)).toEqual({})
  })

  it('drops fields of the wrong type and keeps the rest', () => {
    expect(parseTurnState({ mode: 'learn', suggestions: ['a', 2, 'b'], quiz_section: 5, hint_used: 'yes', question_ord: '4' }))
      .toEqual({ suggestions: ['a', 'b'] })
  })
})

describe('getTurnState', () => {
  it("selects the chat's turn_state and parses it", async () => {
    const { client, calls } = fakeClient({ data: { turn_state: { mode: 'answer', suggestions: ['Go deeper'] } }, error: null })
    expect(await getTurnState(client, 'c1')).toEqual({ mode: 'answer', suggestions: ['Go deeper'] })
    expect(calls).toEqual([['schema', 'tutor'], ['from', 'chats'], ['select', 'turn_state'], ['eq', 'id', 'c1'], ['single']])
  })

  it('throws the error line', async () => {
    const { client } = fakeClient({ data: null, error: { message: 'no\nrow' } })
    await expect(getTurnState(client, 'c1')).rejects.toThrow(/^no row$/)
  })
})

describe('quizQuestionOrd', () => {
  const m = (ord: number, role: 'user' | 'assistant', text: string) => ({ ord, role, text })
  it('is the latest reply when the question was just asked', async () => {
    const { quizQuestionOrd } = await import('./chats')
    expect(quizQuestionOrd([m(0, 'user', 'Quiz me'), m(1, 'assistant', 'Q?')])).toBe(1)
  })
  it('stays on the question after a Hint, not on the hint reply', async () => {
    const { quizQuestionOrd, HINT_TEXT } = await import('./chats')
    const rows = [m(0, 'user', 'Quiz me'), m(1, 'assistant', 'Q?'), m(2, 'user', HINT_TEXT), m(3, 'assistant', 'Hint: …')]
    expect(quizQuestionOrd(rows)).toBe(1)
  })
  it('is the stored question ord, so a typed follow-up mid-quiz leaves the quiz look on the question', async () => {
    const { quizQuestionOrd } = await import('./chats')
    const rows = [m(1, 'user', 'Quiz me'), m(2, 'assistant', 'Q?'), m(3, 'user', 'What is a gear?'), m(4, 'assistant', 'Gears mesh.')]
    expect(quizQuestionOrd(rows, 2)).toBe(2)
    expect(quizQuestionOrd(rows)).toBe(4)  // an old chat, stored before question_ord: the latest reply as before
  })
  it('is null without a reply', async () => {
    const { quizQuestionOrd } = await import('./chats')
    expect(quizQuestionOrd([m(0, 'user', 'hi')])).toBeNull()
    expect(quizQuestionOrd([])).toBeNull()
  })
})
