import type { SupabaseClient } from '@supabase/supabase-js'
import { chatTitle, createChat } from './chats'

export type SendInput = { chatId: string | null; projectId: string; userId: string; text: string }
export type SendDeps = { sb: SupabaseClient; onWaking?: () => void }
export type SendResult = { chatId: string; reply: string }

const WAKE_EVERY_MS = 10 * 60 * 1000
let lastWake = 0

class FunctionFailure extends Error {
  readonly status: number
  constructor(message: string, status: number) { super(message); this.status = status }
}

const oneLine = (s: string) => s.replace(/\s+/g, ' ').trim()

/** Calls an Edge Function; a non-2xx reply throws its `{error}` line with the status. */
async function call<T>(sb: SupabaseClient, name: string, body: object): Promise<T> {
  const { data, error } = await sb.functions.invoke(name, { body })
  if (!error) return data as T
  const res = (error as { context?: unknown }).context
  let message = (error as Error).message
  let status = 0
  if (res instanceof Response) {
    status = res.status
    try {
      const json = await res.json()
      if (typeof json?.error === 'string') message = json.error
    } catch { /* not JSON: keep supabase-js's message */ }
  }
  throw new FunctionFailure(oneLine(message), status)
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

/** A failed send; `chatId` is set so a chat created by this send isn't created twice on retry. */
export class SendError extends Error {
  readonly chatId: string | null
  constructor(message: string, chatId: string | null) { super(message); this.chatId = chatId }
}

/** Sends one turn. Creates the chat on first send; if the sandbox was asleep, wakes it and retries exactly once. */
export async function sendMessage(input: SendInput, deps: SendDeps): Promise<SendResult> {
  let chatId = input.chatId
  try {
    chatId ??= (await createChat(deps.sb, input.projectId, input.userId, chatTitle(input.text))).id
    return { chatId, reply: await turnWithWake(deps, chatId, input.text) }
  } catch (e) {
    throw new SendError((e as Error).message, chatId)
  }
}

async function turnWithWake({ sb, onWaking }: SendDeps, chatId: string, text: string): Promise<string> {
  const turn = async () => (await call<{ reply: string }>(sb, 'tutor-turn', { chat_id: chatId, text })).reply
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
