import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import { FunctionsHttpError } from '@supabase/supabase-js'
import { createChat } from './chats'
import { SendError, sendMessage } from './send'

vi.mock('./chats', async (orig) => ({
  ...(await orig<typeof import('./chats')>()),
  createChat: vi.fn(async () => ({ id: 'new-chat', title: 't', updated_at: '' })),
}))

type Reply = { data?: unknown; status?: number; error?: string }

// supabase-js invoke: 2xx → {data, error: null}; non-2xx → {data: null, error: FunctionsHttpError(Response)}.
function fakeSb(replies: Reply[]) {
  const invoke = vi.fn(async () => {
    const r = replies.shift()
    if (!r) throw new Error('unexpected invoke')
    if (r.status) {
      const res = new Response(JSON.stringify({ error: r.error }), { status: r.status })
      return { data: null, error: new FunctionsHttpError(res) }
    }
    return { data: r.data, error: null }
  })
  return { sb: { functions: { invoke } } as unknown as SupabaseClient, invoke }
}

const base = { chatId: 'c1', projectId: 'p1', userId: 'u1', text: 'What is reranking?', via: 'typed' as const }
const turnOut = { mode: 'answer', suggestions: [], quizSection: null, learn: null }

beforeEach(() => vi.mocked(createChat).mockClear())

describe('sendMessage', () => {
  it('creates a new chat titled chatTitle(text) before the turn', async () => {
    const { sb, invoke } = fakeSb([{ data: { reply: 'hi', chat_id: 'new-chat' } }])
    const text = 'How   does reranking change which passages the tutor sees when the course has many chapters?'
    const out = await sendMessage({ ...base, chatId: null, text }, { sb })
    expect(createChat).toHaveBeenCalledWith(sb, 'p1', 'u1', 'How does reranking change which passages the tutor sees…')
    expect(invoke).toHaveBeenCalledWith('tutor-turn', { body: { chat_id: 'new-chat', text, via: 'typed' } })
    expect(out).toEqual({ chatId: 'new-chat', reply: 'hi', ...turnOut })
  })

  it('uses the existing chat without creating one', async () => {
    const { sb } = fakeSb([{ data: { reply: 'hi', chat_id: 'c1' } }])
    expect(await sendMessage(base, { sb })).toEqual({ chatId: 'c1', reply: 'hi', ...turnOut })
    expect(createChat).not.toHaveBeenCalled()
  })

  it('asleep → wakes, retries once, returns the reply', async () => {
    const { sb, invoke } = fakeSb([
      { status: 503, error: 'asleep' },
      { data: { woke: true } },
      { data: { reply: 'awake now', chat_id: 'c1' } },
    ])
    const onWaking = vi.fn()
    expect(await sendMessage(base, { sb, onWaking })).toEqual({ chatId: 'c1', reply: 'awake now', ...turnOut })
    expect(invoke.mock.calls.map((c) => (c as unknown[])[0])).toEqual(['tutor-turn', 'tutor-wake', 'tutor-turn'])
    expect(onWaking).toHaveBeenCalledTimes(1)
  })

  it('asleep twice → error, no third turn', async () => {
    const { sb, invoke } = fakeSb([
      { status: 503, error: 'asleep' },
      { data: { woke: true } },
      { status: 503, error: 'asleep' },
    ])
    await expect(sendMessage(base, { sb })).rejects.toThrow('asleep')
    expect(invoke).toHaveBeenCalledTimes(3)
  })

  it('asleep but wake finds it already awake → error, no resend (the first turn may still be running)', async () => {
    const { sb, invoke } = fakeSb([{ status: 503, error: 'asleep' }, { data: { woke: false } }])
    await expect(sendMessage(base, { sb })).rejects.toThrow("the tutor didn't answer; try again")
    expect(invoke.mock.calls.map((c) => (c as unknown[])[0])).toEqual(['tutor-turn', 'tutor-wake'])
  })

  it.each([500, 502, 504])('%i (the turn may have run) → error, no wake, no resend', async (status) => {
    const error = "the tutor didn't answer in time; check the chat before resending"
    const { sb, invoke } = fakeSb([{ status, error }])
    await expect(sendMessage(base, { sb })).rejects.toThrow(error)
    expect(invoke).toHaveBeenCalledTimes(1)
  })

  it.each([
    [400, 'bad request: invalid text'],
    [404, 'no such chat'],
    [409, 'this chat is still answering; try again in a moment'],
  ])('the agent\'s %i → throws its line, no wake, no resend', async (status, error) => {
    const { sb, invoke } = fakeSb([{ status, error }])
    await expect(sendMessage(base, { sb })).rejects.toThrow(error)
    expect(invoke).toHaveBeenCalledTimes(1)
  })

  it('429 daily limit → throws its line, no wake, no resend', async () => {
    const error = "the tutor has reached today's limit for everyone; it resets at midnight UTC"
    const { sb, invoke } = fakeSb([{ status: 429, error }])
    await expect(sendMessage(base, { sb })).rejects.toThrow(error)
    expect(invoke).toHaveBeenCalledTimes(1)
  })

  it('wake failure → throws its one line', async () => {
    const { sb } = fakeSb([{ status: 503, error: 'asleep' }, { status: 504, error: "the tutor didn't wake up" }])
    await expect(sendMessage(base, { sb })).rejects.toThrow("the tutor didn't wake up")
  })

  it('error response → throws the one-line message', async () => {
    const { sb, invoke } = fakeSb([{ status: 502, error: 'the model failed:\n  rate limited' }])
    await expect(sendMessage(base, { sb })).rejects.toThrow(/^the model failed: rate limited$/)
    expect(invoke).toHaveBeenCalledTimes(1)
  })

  it('401 → "sign in again"', async () => {
    const { sb } = fakeSb([{ status: 401, error: 'sign in again' }])
    await expect(sendMessage(base, { sb })).rejects.toThrow('sign in again')
  })
})

describe('sendMessage turn fields', () => {
  it('returns mode, suggestions and quiz section, and sends via', async () => {
    const data = { reply: 'Q?', chat_id: 'c1', mode: 'quiz_question', suggestions: [], quiz_section: 'Caching › Writes' }
    const { sb, invoke } = fakeSb([{ data }])
    const out = await sendMessage({ ...base, via: 'chip', text: 'Quiz me on this' }, { sb })
    expect(invoke).toHaveBeenCalledWith('tutor-turn', { body: { chat_id: 'c1', text: 'Quiz me on this', via: 'chip' } })
    expect(out).toEqual({ chatId: 'c1', reply: 'Q?', mode: 'quiz_question', suggestions: [], quizSection: 'Caching › Writes', learn: null })
  })

  it('a button sends its id and no text', async () => {
    const { sb, invoke } = fakeSb([{ data: { reply: 'A hint', chat_id: 'c1', mode: 'quiz_question', suggestions: [] } }])
    await sendMessage({ chatId: 'c1', projectId: 'p1', userId: 'u1', via: 'button', button: 'hint' }, { sb })
    expect(invoke).toHaveBeenCalledWith('tutor-turn', { body: { chat_id: 'c1', via: 'button', button: 'hint' } })
  })

  it('a button needs an existing chat', async () => {
    const { sb, invoke } = fakeSb([])
    await expect(sendMessage({ chatId: null, projectId: 'p1', userId: 'u1', via: 'button', button: 'idk' }, { sb }))
      .rejects.toThrow(/existing chat/)
    expect(invoke).not.toHaveBeenCalled()
    expect(createChat).not.toHaveBeenCalled()
  })

  it('unknown mode or suggestions of the wrong type → a plain answer with no chips', async () => {
    const { sb } = fakeSb([{ data: { reply: 'hi', chat_id: 'c1', mode: 'weird', suggestions: 'x', quiz_section: 3 } }])
    expect(await sendMessage(base, { sb })).toEqual({ chatId: 'c1', reply: 'hi', ...turnOut })
  })

  it("returns a Learn chat's learn view; a Learn button sends its id", async () => {
    const learn = { phase: 'diagnostic', goal_level: 4, subskills: [{ name: 'Tokens', level: 1, placed: true, gaps: [] }],
      diagnostic_checks: 1, question_open: true, hint_used: false, next_action: 'answer', rounds: [[]], second_try: false, reviews: [] }
    const { sb, invoke } = fakeSb([{ data: { reply: 'Q2?', chat_id: 'c1', mode: 'learn', suggestions: [], quiz_section: null, learn } }])
    const out = await sendMessage({ chatId: 'c1', projectId: 'p1', userId: 'u1', via: 'button', button: 'just_tell_me' }, { sb })
    expect(invoke).toHaveBeenCalledWith('tutor-turn', { body: { chat_id: 'c1', via: 'button', button: 'just_tell_me' } })
    expect(out.learn).toEqual(learn)
  })

  it('a refused button (409) throws the server line', async () => {
    const error = 'hint already used for this question'
    const { sb, invoke } = fakeSb([{ status: 409, error }])
    await expect(sendMessage({ chatId: 'c1', projectId: 'p1', userId: 'u1', via: 'button', button: 'hint' }, { sb }))
      .rejects.toThrow(error)
    expect(invoke).toHaveBeenCalledTimes(1)
  })
})

describe('sendMessage errors', () => {
  const failWith = (context: unknown) => ({
    functions: { invoke: vi.fn(async () => ({ data: null, error: new FunctionsHttpError(context) })) },
  }) as unknown as SupabaseClient

  it("shows the platform's own {message} when there is no {error} (e.g. a function timeout)", async () => {
    const res = new Response(JSON.stringify({ code: 'WORKER_LIMIT', message: 'Function exceeded its time limit' }),
      { status: 546 })
    await expect(sendMessage(base, { sb: failWith(res) })).rejects.toThrow(/^Function exceeded its time limit$/)
  })

  it('a non-JSON error body → a line with the status, never the generic supabase-js text', async () => {
    const res = new Response('<html>upstream timeout</html>', { status: 504 })
    await expect(sendMessage(base, { sb: failWith(res) })).rejects.toThrow(/^the tutor's server answered HTTP 504$/)
  })

  it('reads {error} from a response object that is not this realm\'s Response', async () => {
    const context = { status: 500, text: async () => JSON.stringify({ error: 'the tutor is misconfigured' }) }
    await expect(sendMessage(base, { sb: failWith(context) })).rejects.toThrow(/^the tutor is misconfigured$/)
  })

  it('a failed first send keeps the created chat id on the error', async () => {
    const { sb } = fakeSb([{ status: 500, error: 'boom' }])
    await expect(sendMessage({ ...base, chatId: null }, { sb })).rejects.toMatchObject({ message: 'boom', chatId: 'new-chat' })
  })
})

describe('sendMessage at the message limit', () => {
  it('a 429 limit reply throws a SendError carrying the limit, with the one message', async () => {
    const body = { error: 'limit', limit: 'messages', used: 100, max: 100, resets_on: '2027-01-01' }
    const invoke = vi.fn(async () => ({
      data: null, error: new FunctionsHttpError(new Response(JSON.stringify(body), { status: 429 })),
    }))
    const sb = { functions: { invoke } } as unknown as SupabaseClient
    const err = await sendMessage(base, { sb }).catch((e) => e)
    expect(err).toBeInstanceOf(SendError)
    expect(err.limit).toEqual({ limit: 'messages', used: 100, max: 100, resets_on: '2027-01-01' })
    expect(err.message).toBe("You've used all 100 messages this month. More on January 1.")
    expect(err.chatId).toBe('c1')
    expect(invoke).toHaveBeenCalledTimes(1)
  })
})
