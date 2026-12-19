import type { Page, Route } from '@playwright/test'
import { SUPABASE_URL } from '../playwright.config'

export const USER = { id: 'user-1', email: 'learner@example.com' }
export const PROJECT = { id: 'proj-1', name: 'System Design' }

export const WEB_CITE = 'Hello Interview › Support Agent › High-Level Design'
export const PDF_CITE = 'Interview Handbook › Caching › Write policies, p. 112'
export const CITED_REPLY = `Put a queue in front of the agents [${WEB_CITE}](https://example.com/a). `
  + `Pick write-through when reads must be fresh [${PDF_CITE}].`
export const GRADED_REPLY = '**1/2 — Partial.** You named write-through but not its cost.'

type Chat = { id: string; project_id: string; title: string; updated_at: string }
type Msg = { chat_id: string; ord: number; role: 'user' | 'assistant'; text: string }
type FnReply = { status: number; json: unknown }

export type Options = {
  chats?: { id: string; title: string; messages?: [Msg['role'], string][] }[]
  /** Answer for the n-th tutor-turn call (from 1); undefined = success with `reply`. */
  turn?: (n: number) => FnReply | undefined
  reply?: string
  woke?: boolean
}

const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*',
  'access-control-allow-methods': 'GET, POST, PATCH, DELETE, OPTIONS',
  'access-control-expose-headers': '*',
}

const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url')
const EXP = 4_102_444_800  // 2100-01-01
const JWT = `${b64({ alg: 'HS256', typ: 'JWT' })}.${b64({ sub: USER.id, email: USER.email, exp: EXP, role: 'authenticated' })}.sig`
const AUTH_USER = { id: USER.id, email: USER.email, aud: 'authenticated', role: 'authenticated', app_metadata: {}, user_metadata: {}, created_at: '2026-01-01T00:00:00Z' }

/** `?col=eq.value` filter from a PostgREST URL. */
const eq = (url: URL, col: string) => url.searchParams.get(col)?.replace(/^eq\./, '')

/** Answers every call to the fake Supabase origin from an in-memory store kept for this test. */
export async function fakeSupabase(page: Page, opts: Options = {}) {
  let clock = Date.parse('2026-12-01T00:00:00Z')
  const now = () => new Date(clock += 1000).toISOString()
  const chats: Chat[] = []
  const messages: Msg[] = []
  for (const c of opts.chats ?? []) {
    chats.push({ id: c.id, project_id: PROJECT.id, title: c.title, updated_at: now() })
    c.messages?.forEach(([role, text], ord) => messages.push({ chat_id: c.id, ord, role, text }))
  }
  const store = { chats, messages, turns: 0, wakes: 0 }

  await page.route(`${SUPABASE_URL}/**`, async (route: Route) => {
    const req = route.request()
    const url = new URL(req.url())
    const method = req.method()
    const send = (status: number, json?: unknown) => route.fulfill({
      status, headers: { ...CORS, 'content-type': 'application/json' },
      body: json === undefined ? '' : JSON.stringify(json),
    })
    if (method === 'OPTIONS') return send(204)
    const body = req.postData() ? req.postDataJSON() : {}

    switch (`${method} ${url.pathname}`) {
      case 'POST /auth/v1/token':
        return send(200, { access_token: JWT, token_type: 'bearer', expires_in: 3600, expires_at: EXP, refresh_token: 'refresh', user: AUTH_USER })
      case 'GET /auth/v1/user':
        return send(200, AUTH_USER)
      case 'POST /auth/v1/logout':
        return send(204)
      case 'GET /rest/v1/projects':
        return send(200, [PROJECT])
      case 'GET /rest/v1/chats':
        return send(200, chats.filter((c) => c.project_id === eq(url, 'project_id'))
          .toSorted((a, b) => b.updated_at.localeCompare(a.updated_at)))
      case 'POST /rest/v1/chats': {
        const chat = { id: `chat-${chats.length + 1}`, project_id: body.project_id, title: body.title, updated_at: now() }
        chats.push(chat)
        const single = req.headers().accept?.includes('vnd.pgrst.object')
        return send(201, single ? chat : [chat])
      }
      case 'PATCH /rest/v1/chats': {
        const i = chats.findIndex((c) => c.id === eq(url, 'id'))
        if (i >= 0) chats[i] = { ...chats[i], ...body }
        return send(204)
      }
      case 'DELETE /rest/v1/chats': {
        const i = chats.findIndex((c) => c.id === eq(url, 'id'))
        if (i >= 0) chats.splice(i, 1)
        return send(204)
      }
      case 'GET /rest/v1/chat_messages':
        return send(200, messages.filter((m) => m.chat_id === eq(url, 'chat_id')).map(({ ord, role, text }) => ({ ord, role, text })))
      case 'POST /functions/v1/tutor-wake':
        store.wakes++
        return send(200, { woke: opts.woke ?? false })
      case 'POST /functions/v1/tutor-turn': {
        const forced = opts.turn?.(++store.turns)
        if (forced) return send(forced.status, forced.json)
        const reply = opts.reply ?? CITED_REPLY
        const ord = messages.filter((m) => m.chat_id === body.chat_id).length
        messages.push({ chat_id: body.chat_id, ord, role: 'user', text: body.text },
          { chat_id: body.chat_id, ord: ord + 1, role: 'assistant', text: reply })
        const chat = chats.find((c) => c.id === body.chat_id)
        if (chat) chat.updated_at = now()
        return send(200, { reply })
      }
    }
    return send(404, { message: `fake-supabase: no route for ${method} ${url.pathname}` })
  })
  return store
}

/** Signs in through the real login form and waits for the dashboard. */
export async function logIn(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(USER.email)
  await page.getByLabel('Password').fill('correct horse')
  await page.getByRole('button', { name: 'Log in' }).click()
  await page.waitForURL('/app')
}
