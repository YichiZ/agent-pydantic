import type { SupabaseClient } from '@supabase/supabase-js'
import { chatTitle, createChat, parseTurnState, type TurnMode } from './chats'
import { parseLearnView, type LearnView } from './learn'
import { limitMessage, parseLimit, type LimitHit } from './limits'

export type Via = 'typed' | 'starter' | 'chip' | 'button'
export type QuizButton = 'idk' | 'hint' | 'end_quiz'
/** Learn buttons (§5.7): `review` and `just_tell_me`, `harder`, `easier` use a message; `start_over` makes no model call;
 * `round_review` writes a finished round's review and adds no message. */
export type LearnButton = 'idk' | 'hint' | 'just_tell_me' | 'harder' | 'easier' | 'review' | 'start_over' | 'round_review'
export type TurnButton = QuizButton | LearnButton
/** Exactly one of `text` or `button`: a button sends its id and the server writes the message. */
export type SendInput = { chatId: string | null; projectId: string; userId: string; via: Via }
  & ({ text: string; button?: undefined } | { button: TurnButton; text?: undefined })
/** `onCreated`: the first send made a chat (before its reply), so the chat list can show it at once. */
export type SendDeps = { sb: SupabaseClient; onWaking?: () => void; onCreated?: (chatId: string) => void }
export type SendResult = {
  chatId: string; reply: string; mode: TurnMode; suggestions: string[]; quizSection: string | null
  /** Set in a Learn chat only. */
  learn: LearnView | null
}
type TurnBody = { chat_id: string; via: Via; text?: string; button?: TurnButton }
type TurnReply = { reply: string; mode?: unknown; suggestions?: unknown; quiz_section?: unknown; learn?: unknown }

const WAKE_EVERY_MS = 10 * 60 * 1000
let lastWake = 0

class FunctionFailure extends Error {
  readonly status: number
  readonly limit: LimitHit | null
  constructor(message: string, status: number, limit: LimitHit | null = null) {
    super(message); this.status = status; this.limit = limit
  }
}

const oneLine = (s: string) => s.replace(/\s+/g, ' ').trim()

type ErrorResponse = { status: number; text: () => Promise<string> }
const isErrorResponse = (r: unknown): r is ErrorResponse =>
  typeof (r as ErrorResponse | null)?.status === 'number' && typeof (r as ErrorResponse).text === 'function'

/** The failure for a non-2xx reply: a request-time limit (429, §4.5.1) as its one message; else our `{error}`,
 * else the platform's `{message}` (e.g. a function timeout), else the status. Never supabase-js's generic
 * "Edge Function returned a non-2xx status code". */
async function failure(res: ErrorResponse): Promise<FunctionFailure> {
  let json: { error?: unknown; message?: unknown } | null = null
  try { json = JSON.parse(await res.text()) } catch { /* not JSON */ }
  const limit = parseLimit(res.status, json)
  if (limit) return new FunctionFailure(limitMessage(limit), res.status, limit)
  const line = typeof json?.error === 'string' ? json.error
    : typeof json?.message === 'string' ? json.message : `the tutor's server answered HTTP ${res.status}`
  return new FunctionFailure(oneLine(line), res.status)
}

/** Calls an Edge Function; a non-2xx reply throws its error line with the status. */
export async function call<T>(sb: SupabaseClient, name: string, body: object): Promise<T> {
  const { data, error } = await sb.functions.invoke(name, { body })
  if (!error) return data as T
  // supabase-js v2: FunctionsHttpError.context is the Response. Duck-typed: instanceof fails across realms.
  const res = (error as { context?: unknown }).context
  if (!isErrorResponse(res)) throw new FunctionFailure(oneLine((error as Error).message), 0)
  throw await failure(res)
}

/** Wakes the sandbox; `woke` is true only if it was asleep and had to be started. */
async function wake(sb: SupabaseClient): Promise<{ woke: boolean }> {
  const out = await call<{ woke: boolean }>(sb, 'tutor-wake', {})
  lastWake = Date.now()
  return out
}

/** Fire-and-forget wake when a chat is opened, at most once per 10 minutes; failures are silent. */
export function prewarm(sb: SupabaseClient): void {
  if (Date.now() - lastWake < WAKE_EVERY_MS) return
  lastWake = Date.now()
  wake(sb).catch(() => { lastWake = 0 })
}

/** A failed send; `chatId` is set so a chat created by this send isn't created twice on retry. `limit`: the
 * monthly message limit refused it. */
export class SendError extends Error {
  readonly chatId: string | null
  readonly limit: LimitHit | null
  constructor(message: string, chatId: string | null, limit: LimitHit | null = null) {
    super(message); this.chatId = chatId; this.limit = limit
  }
}

/** Sends one turn. Creates the chat on first send; if the sandbox was asleep, wakes it and retries exactly once. */
export async function sendMessage(input: SendInput, deps: SendDeps): Promise<SendResult> {
  let chatId = input.chatId
  try {
    if (input.button !== undefined && !chatId) throw new Error('a button needs an existing chat')
    if (!chatId) {
      chatId = (await createChat(deps.sb, input.projectId, input.userId, chatTitle(input.text ?? ''))).id
      deps.onCreated?.(chatId)
    }
    const body: TurnBody = input.button !== undefined
      ? { chat_id: chatId, via: input.via, button: input.button }
      : { chat_id: chatId, text: input.text, via: input.via }
    const out = await turnWithWake(deps, body)
    // An unknown mode reads as a plain answer, with no chips.
    const { mode = 'answer', suggestions = [], quizSection = null } = parseTurnState(out)
    return { chatId, reply: out.reply, mode, suggestions, quizSection, learn: parseLearnView(out.learn) }
  } catch (e) {
    throw new SendError((e as Error).message, chatId, e instanceof FunctionFailure ? e.limit : null)
  }
}

async function turnWithWake({ sb, onWaking }: SendDeps, body: TurnBody): Promise<TurnReply> {
  const turn = () => call<TurnReply>(sb, 'tutor-turn', body)
  try {
    return await turn()
  } catch (e) {
    if (!(e instanceof FunctionFailure && e.status === 503)) throw e
  }
  onWaking?.()
  // Resend only if it really was asleep: if it was up, the first turn may still be running and would run twice.
  if (!(await wake(sb)).woke) throw new Error("the tutor didn't answer; try again")
  return turn()
}
