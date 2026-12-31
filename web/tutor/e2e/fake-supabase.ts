import type { Page, Route } from '@playwright/test'
import { SUPABASE_URL } from '../playwright.config'

export const USER = { id: 'user-1', email: 'learner@example.com' }
export const PROJECT_PROMPTS = ['How do I design a support agent end to end?', 'When should a cache be write-through?']
export const PROJECT = {
  id: 'proj-1', name: 'System Design', template_id: null, starter_prompts: PROJECT_PROMPTS, created_at: '2026-11-01T00:00:00Z',
}
/** What `ensure_starter_projects` seeds for a new user. */
export const STARTER_PROMPTS = ['What is the agent loop?', 'How do agents recover from tool errors?']
export const STARTER_PROJECT = {
  id: 'proj-starter', name: 'Agentic system design', template_id: 'tmpl-asd', starter_prompts: STARTER_PROMPTS,
  created_at: '2026-12-01T00:00:00Z',
}
const TEMPLATE_PROJECTS: Record<string, { name: string; prompts: string[] }> = {
  'agentic-system-design': { name: 'Agentic system design', prompts: STARTER_PROMPTS },
  'ai-engineering': { name: 'AI engineering', prompts: ['What makes a good eval?', 'How does RAG fail?'] },
}

/** The starter lessons every copy of Agentic system design gets, in course order. */
export const LESSONS = [
  'Introduction', 'LLM Fundamentals', 'Agents and Harnesses', 'Tool Use', 'Planning and Reasoning', 'Retrieval',
  'Memory', 'Multi-Agent Systems', 'Evaluation', 'Guardrails and Safety', 'Deployment and Cost',
]
const SOURCE_COLUMNS = 'id,project_id,name,kind,origin,status,byte_size,db_bytes,hidden_at,meta,template_source_id,created_at'
type Source = {
  id: string; project_id: string; name: string; kind: 'web' | 'pdf'; origin: string | null; status: string
  byte_size: number | null; db_bytes: number; hidden_at: string | null
  meta: Record<string, unknown>; template_source_id: string | null; created_at: string
}
function lessons(projectId: string): Source[] {
  return LESSONS.map((name, i) => ({
    id: `${projectId}-src-${i + 1}`, project_id: projectId, name, kind: 'web',
    origin: `https://www.hellointerview.com/learn/agentic/${name.toLowerCase().replace(/\W+/g, '-')}`,
    status: 'ready', byte_size: null, db_bytes: 0, hidden_at: null,
    meta: { collection: 'Hello Interview', sort_order: i + 1, passages: 12 + ((i * 7) % 15) },
    template_source_id: `tmpl-src-${i + 1}`, created_at: '2026-12-01T00:00:00Z',
  }))
}
const MAX_BYTES = 26_214_400

export const WEB_CITE = 'Hello Interview › Support Agent › High-Level Design'
export const PDF_CITE = 'Interview Handbook › Caching › Write policies, p. 112'
export const CITED_REPLY = `Put a queue in front of the agents [${WEB_CITE}](https://example.com/a). `
  + `Pick write-through when reads must be fresh [${PDF_CITE}].`
export const GRADED_REPLY = '**1/2 — Partial.** You named write-through but not its cost.'
export const SUGGESTIONS = ['Quiz me on this', 'Compare write-through with write-back', 'Go deeper: cache stampedes']
export const QUIZ_SECTION = 'Interview Handbook › Caching › Write policies and their failure modes'
export const QUIZ_QUESTION = 'What does a write-through cache cost you on every write, and when is that worth paying?'
export const HINT_REPLY = 'Hint: think about how many places a single write has to reach before it returns.'
export const END_QUIZ_REPLY = 'Quiz ended. Ask anything, or start another quiz.'

type TurnState = { mode?: string; suggestions?: string[]; quiz_section?: string | null; hint_used?: boolean; question_ord?: number }
type Chat = { id: string; project_id: string; title: string; updated_at: string; turn_state: TurnState; kind?: string }
type Project = typeof PROJECT | typeof STARTER_PROJECT
type Msg = { chat_id: string; ord: number; role: 'user' | 'assistant'; text: string }
type FnReply = { status: number; json: unknown }

export type Options = {
  chats?: { id: string; title: string; messages?: [Msg['role'], string][]; turn_state?: TurnState; project_id?: string; updated_at?: string }[]
  /** Answer for the n-th tutor-turn call (from 1); undefined = success with `reply`. */
  turn?: (n: number) => FnReply | undefined
  reply?: string
  woke?: boolean
  /** A typed or chip message containing "quiz me" opens a quiz question; the quiz buttons work as on the server. */
  quiz?: boolean
  /** A brand-new user: no projects until `ensure_starter_projects` seeds the starter one. */
  newUser?: boolean
  /** Messages used this month (of 100); at 100 a typed turn gets the 429 limit reply. */
  messagesUsed?: number
  /** Template slugs from `my_usage().templates`; by default an existing user also has `ai-engineering` (migrated). */
  templates?: string[]
  /** Step 7: `delete_my_account` fails with this message. */
  deleteAccountError?: string
  uploads?: UploadOptions
  /** Learn sessions that already exist (see the Learn block). */
  learnSessions?: LearnPreset[]
}

const BUTTON_TEXT: Record<string, string> = { idk: "I don't know.", hint: 'Give me a hint.', end_quiz: 'End quiz.' }

/** The fake turn: the reply and the chat's next turn state, or a 409 line for a refused quiz button. `replyOrd`: the
 * reply's message ord, stored as a new question's `question_ord` as the server does. */
function fakeTurn(opts: Options, state: TurnState, body: { text?: string; button?: string }, replyOrd: number): { reply: string; state: TurnState } | string {
  const open = state.mode === 'quiz_question'
  if (body.button) {
    if (!open) return 'no quiz question is open'
    if (body.button === 'hint') {
      if (state.hint_used) return 'hint already used for this question'
      return { reply: HINT_REPLY, state: { ...state, hint_used: true } }
    }
    if (body.button === 'end_quiz') return { reply: END_QUIZ_REPLY, state: { mode: 'answer', suggestions: [] } }
    return { reply: GRADED_REPLY, state: { mode: 'quiz_grade', suggestions: ['Next question', 'Explain what I missed'] } }
  }
  if (opts.quiz && /quiz me/i.test(body.text ?? '')) {
    return { reply: QUIZ_QUESTION, state: { mode: 'quiz_question', suggestions: [], quiz_section: QUIZ_SECTION, hint_used: false, question_ord: replyOrd } }
  }
  if (open) return { reply: opts.reply ?? CITED_REPLY, state }  // a follow-up mid-quiz keeps the question open
  return { reply: opts.reply ?? CITED_REPLY, state: { mode: 'answer', suggestions: SUGGESTIONS, quiz_section: null } }
}

const CORS = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*',
  'access-control-allow-methods': 'GET, POST, PATCH, DELETE, OPTIONS',
  'access-control-expose-headers': '*',
}

const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url')
export const EXP = 4_102_444_800  // 2100-01-01
export const JWT = `${b64({ alg: 'HS256', typ: 'JWT' })}.${b64({ sub: USER.id, email: USER.email, exp: EXP, role: 'authenticated' })}.sig`
const AUTH_USER = { id: USER.id, email: USER.email, aud: 'authenticated', role: 'authenticated', app_metadata: {}, user_metadata: {}, created_at: '2026-01-01T00:00:00Z' }

/** `?col=eq.value` filter from a PostgREST URL. */
const eq = (url: URL, col: string) => url.searchParams.get(col)?.replace(/^eq\./, '')

// --- step 5: uploads (begin) ---
export type UploadOptions = {
  /** Extra rows in PROJECT (user PDFs by default), e.g. mixed states for screenshots. */
  sources?: Partial<Source>[]
  /** New projects already created this month (of 2). */
  projectsUsed?: number
  /** Bytes already used outside the rows here. */
  kbUsed?: number
  filesUsed?: number
}
export const READY_PASSAGES = 42
const READY_DB_BYTES = 1_258_291  // 1.2 MB

/** Uploads as the browser sees them. A PDF named with "broken" fails indexing (no_text) once, then Retry works; one
 * named with "upload-fail" is refused by Storage. After tutor-index a row reads pending, indexing, then ready on
 * the next three source reads. Records inserts, Storage paths uploaded, signed, removed, and tutor-index calls. */
function uploadsState(opts: UploadOptions, sources: Source[], projects: Project[], now: () => string) {
  let n = 0
  for (const over of opts.sources ?? []) {
    const id = over.id ?? `src-seed-${++n}`
    sources.push({
      id, project_id: PROJECT.id, name: `${id}.pdf`, kind: 'pdf', origin: `${USER.id}/${id}.pdf`, status: 'ready',
      byte_size: 1_048_576, db_bytes: 0, hidden_at: null, meta: {}, template_source_id: null, created_at: now(), ...over,
    })
  }
  const st = {
    projectsUsed: opts.projectsUsed ?? 0, kbUsed: opts.kbUsed ?? 0, filesUsed: opts.filesUsed ?? 0,
    inserts: [] as Record<string, unknown>[], uploaded: [] as string[], signed: [] as string[], removed: [] as string[],
    indexed: [] as string[][], polls: new Map<string, number>(),
    retried: new Set(sources.filter((x) => x.status === 'failed').map((x) => x.id)),  // a seeded failure Retries fine
  }
  const own = () => sources.filter((x) => !x.template_source_id)
  const sum = (k: 'db_bytes' | 'byte_size') => own().reduce((t, x) => t + (x[k] ?? 0), 0)
  const advance = () => {
    for (const [id, polls] of st.polls) {
      const row = sources.find((x) => x.id === id)
      if (!row) { st.polls.delete(id); continue }
      st.polls.set(id, polls + 1)
      if (polls === 0) continue  // the first read after tutor-index still shows Pending
      if (polls === 1) row.status = 'indexing'
      else if (row.name.includes('broken') && !st.retried.has(id)) {
        Object.assign(row, { status: 'failed', meta: { error: 'no_text', indexed_at: now() } })
        st.retried.add(id)
        st.polls.delete(id)
      } else {
        Object.assign(row, {
          status: 'ready', db_bytes: READY_DB_BYTES,
          meta: { passages: READY_PASSAGES, parse_mode: 'bookmarks', indexed_at: now() },
        })
        st.polls.delete(id)
      }
    }
  }
  type Send = (status: number, json?: unknown) => Promise<void>
  /** Answers an uploads call, or returns false to let the main switch answer it. */
  async function route(route: Route, url: URL, method: string, send: Send): Promise<boolean> {
    const req = route.request()
    const json = () => (req.postData() ? req.postDataJSON() : {})
    const path = decodeURIComponent(url.pathname)
    const one = req.headers().accept?.includes('vnd.pgrst.object')
    const done = async (status: number, body?: unknown) => { await send(status, body); return true }
    if (method === 'GET' && path === '/rest/v1/sources') { advance(); return false }
    if (method === 'POST' && path === '/rest/v1/sources') {
      const body = json()
      st.inserts.push(body)
      const extra = Object.keys(body).filter((k) => !['project_id', 'name', 'kind', 'origin', 'byte_size'].includes(k))
      if (extra.length) return done(403, { message: `fake-supabase: column ${extra[0]} not allowed` })
      const free = MAX_BYTES - st.filesUsed - sum('byte_size')
      if (body.byte_size > free) {
        const left = Math.round(free / 104_857.6) / 10
        return done(403, { message: `Not enough file storage left (${left} of 25 MB). Remove a source to make room.` })
      }
      let name = body.name as string
      for (let k = 2; sources.some((x) => x.project_id === body.project_id && x.name === name); k++) {
        name = (body.name as string).replace(/(\.pdf)?$/i, ` (${k})$1`)
      }
      const id = `src-u${st.inserts.length}`
      const row: Source = {
        id, project_id: body.project_id, name, kind: 'pdf', origin: `${USER.id}/${id}.pdf`, status: 'pending',
        byte_size: body.byte_size, db_bytes: 0, hidden_at: null, meta: {}, template_source_id: null, created_at: now(),
      }
      sources.push(row)
      const out = { id, name, origin: row.origin }
      return done(201, one ? out : [out])
    }
    if (method === 'PATCH' && path === '/rest/v1/sources') {
      const row = own().find((x) => x.id === eq(url, 'id'))
      const body = json()
      if (sources.some((x) => x !== row && x.project_id === row?.project_id && x.name === body.name)) {
        return done(409, { code: '23505', message: 'duplicate key value violates unique constraint' })
      }
      if (row) row.name = body.name
      return done(204)
    }
    if (method === 'DELETE' && path === '/rest/v1/sources') {
      const i = sources.findIndex((x) => x.id === eq(url, 'id') && !x.template_source_id)
      if (i >= 0) sources.splice(i, 1)
      return done(204)
    }
    if (method === 'POST' && path === '/rest/v1/rpc/create_project') {
      if (st.projectsUsed >= 2) {
        return done(200, { error: 'limit', limit: 'projects', used: st.projectsUsed, max: 2, resets_on: '2027-01-01' })
      }
      st.projectsUsed++
      const id = `proj-new-${st.projectsUsed}`
      projects.push({ id, name: json().project_name, template_id: null, starter_prompts: [], created_at: now() })
      return done(200, { id })
    }
    const object = path.match(/^\/storage\/v1\/object\/kb-files\/(.+)$/)
    if (method === 'POST' && object) {
      const row = own().find((x) => x.origin === object[1] && x.status === 'pending')
      if (!row || row.name.includes('upload-fail')) return done(400, { statusCode: '403', error: 'Unauthorized', message: 'new row violates row-level security policy' })
      st.uploaded.push(object[1])
      return done(200, { Key: `kb-files/${object[1]}`, Id: 'obj' })
    }
    if (method === 'DELETE' && path === '/storage/v1/object/kb-files') {
      const { prefixes = [] } = json() as { prefixes?: string[] }
      st.removed.push(...prefixes)
      return done(200, prefixes.map((name) => ({ name })))
    }
    const sign = path.match(/^\/storage\/v1\/object\/sign\/kb-files\/(.+)$/)
    if (method === 'POST' && sign) {
      st.signed.push(sign[1])
      return done(200, { signedURL: `/object/sign/kb-files/${sign[1]}?token=fake` })
    }
    if (method === 'GET' && sign) {
      await route.fulfill({
        status: 200, body: '%PDF-1.4 fake',
        headers: { 'content-type': 'application/pdf', 'content-disposition': `attachment; filename="${url.searchParams.get('download') ?? 'file.pdf'}"` },
      })
      return true
    }
    if (method === 'POST' && path === '/functions/v1/tutor-index') {
      const ids = (json() as { source_ids: string[] }).source_ids
      st.indexed.push(ids)
      for (const id of ids) {
        const row = own().find((x) => x.id === id)
        if (row) { Object.assign(row, { status: 'pending', meta: {} }); st.polls.set(id, 0) }
      }
      return done(200, { queued: ids, skipped: [] })
    }
    return false
  }
  return { st, route, kbBytes: () => st.kbUsed + sum('db_bytes'), fileBytes: () => st.filesUsed + sum('byte_size') }
}
// --- step 5: uploads (end) ---

// --- step 6: links (begin) ---
export const LINK_PASSAGES = 12
const LINK_DB_BYTES = 51_200  // 50 KB
const LINK_FILE_BYTES = 18_432  // the snapshot, 18 KB
/** The database trigger's check on a browser link (https, no spaces or user info, port 443, at most 2048 chars). */
const HTTPS_LINK = /^https:\/\/[^\s/@:?#]+(:443)?([/?#]\S*)?$/i

/** The page title the fake indexer gives a link: its last path segment in title case ("caching-guide" → "Caching Guide"). */
export function linkTitle(url: string): string {
  const seg = new URL(url).pathname.split('/').filter(Boolean).pop() ?? new URL(url).hostname
  return seg.split(/[-_]/).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ')
}

/** Links as the browser sees them: a kind 'web' insert keeps its URL as origin; after tutor-index the row reads
 * indexing, then ready on the next source reads, named after its page title the first time (snapshot in Storage at
 * {uid}/{id}.md). A URL containing "login" fails with needs_login; Refresh of one containing "flaky" fails with
 * http_503 and keeps its last copy (meta.indexed_at stays). Records link inserts and tutor-index calls. */
function linksState(sources: Source[], now: () => string) {
  const st = { inserts: [] as Record<string, unknown>[], indexed: [] as string[][], polls: new Map<string, number>() }
  const advance = () => {
    for (const [id, polls] of st.polls) {
      const row = sources.find((x) => x.id === id)
      if (!row) { st.polls.delete(id); continue }
      st.polls.set(id, polls + 1)
      if (polls === 0) continue  // still Indexing… on the first read
      st.polls.delete(id)
      const url = row.origin ?? ''
      const refresh = !!row.meta.indexed_at
      if (url.includes('login') && !refresh) Object.assign(row, { status: 'failed', meta: { error: 'needs_login' } })
      else if (url.includes('flaky') && refresh) Object.assign(row, { status: 'failed', meta: { ...row.meta, error: 'http_503' } })
      else {
        if (!refresh) {
          let name = linkTitle(url)
          for (let k = 2; sources.some((x) => x !== row && x.project_id === row.project_id && x.name === name); k++) name = `${linkTitle(url)} (${k})`
          row.name = name
        }
        Object.assign(row, {
          status: 'ready', byte_size: LINK_FILE_BYTES, db_bytes: LINK_DB_BYTES,
          meta: { passages: LINK_PASSAGES, parse_mode: 'web', indexed_at: now() },
        })
      }
    }
  }
  async function route(url: URL, method: string, body: () => Record<string, unknown>, send: (s: number, j?: unknown) => Promise<void>, one: boolean): Promise<boolean> {
    const path = decodeURIComponent(url.pathname)
    if (method === 'GET' && path === '/rest/v1/sources') { advance(); return false }
    if (method === 'POST' && path === '/rest/v1/sources' && body().kind === 'web') {
      const b = body()
      st.inserts.push(b)
      const origin = String(b.origin)
      if (!HTTPS_LINK.test(origin) || origin.length > 2048) {
        await send(400, { code: 'P0001', message: 'Only https:// links on port 443 can be added.' })
        return true
      }
      const id = `src-l${st.inserts.length}`
      sources.push({
        id, project_id: String(b.project_id), name: String(b.name), kind: 'web', origin, status: 'pending', byte_size: 0,
        db_bytes: 0, hidden_at: null, meta: {}, template_source_id: null, created_at: now(),
      })
      const out = { id, name: b.name, origin }
      await send(201, one ? out : [out])
      return true
    }
    if (method === 'POST' && path === '/functions/v1/tutor-index') {
      const ids = (body() as { source_ids: string[] }).source_ids
      const rows = ids.map((id) => sources.find((x) => x.id === id && !x.template_source_id))
      if (!rows.every((r) => r?.kind === 'web')) return false  // PDFs: step 5's handler
      st.indexed.push(ids)
      const skipped = []
      for (const row of rows as Source[]) {
        if (row.status === 'indexing') { skipped.push({ id: row.id, reason: "It's already indexing or indexed." }); continue }
        row.status = 'indexing'
        st.polls.set(row.id, 0)
      }
      await send(200, { queued: ids.filter((id) => !skipped.some((s) => s.id === id)), skipped })
      return true
    }
    return false
  }
  return { st, route }
}
// --- step 6: links (end) ---

/** Answers every call to the fake Supabase origin from an in-memory store kept for this test. */
export async function fakeSupabase(page: Page, opts: Options = {}) {
  let clock = Date.parse('2026-12-01T00:00:00Z')
  const now = () => new Date(clock += 1000).toISOString()
  const chats: Chat[] = []
  const messages: Msg[] = []
  for (const c of opts.chats ?? []) {
    chats.push({ id: c.id, project_id: c.project_id ?? PROJECT.id, title: c.title, updated_at: c.updated_at ?? now(), turn_state: c.turn_state ?? {} })
    c.messages?.forEach(([role, text], ord) => messages.push({ chat_id: c.id, ord, role, text }))
  }
  const projects: Project[] = opts.newUser ? [] : [PROJECT]
  const sources: Source[] = opts.newUser ? [] : lessons(PROJECT.id)
  const uploads = uploadsState(opts.uploads ?? {}, sources, projects, now)
  const links = linksState(sources, now)  // step 6
  const store = {
    chats, messages, projects, sources, seeded: !opts.newUser, ensures: 0, turns: 0, wakes: 0, uploads: uploads.st,
    links: links.st,  // step 6
    bodies: [] as Record<string, unknown>[], messagesUsed: opts.messagesUsed ?? 0,
    deleteRequests: 0,  // step 7
  }
  const learn = fakeLearn({ chats, messages, sources, now, store, presets: opts.learnSessions ?? [] })
  const usage = () => ({
    plan: 'free', messages: { used: store.messagesUsed, max: 100, resets_on: '2027-01-01' },
    projects: { used: uploads.st.projectsUsed, max: 2, resets_on: '2027-01-01' },
    kb_bytes: { used: uploads.kbBytes(), max: MAX_BYTES }, file_bytes: { used: uploads.fileBytes(), max: MAX_BYTES },
    templates: opts.templates ?? (opts.newUser ? ['agentic-system-design'] : ['agentic-system-design', 'ai-engineering']),
  })

  await page.route(`${SUPABASE_URL}/**`, async (route: Route) => {
    const req = route.request()
    const url = new URL(req.url())
    const method = req.method()
    const send = (status: number, json?: unknown) => route.fulfill({
      status, headers: { ...CORS, 'content-type': 'application/json' },
      body: json === undefined ? '' : JSON.stringify(json),
    })
    if (method === 'OPTIONS') return send(204)
    const reqBody = () => (req.postData() ? req.postDataJSON() : {})
    if (await links.route(url, method, reqBody, send, !!req.headers().accept?.includes('vnd.pgrst.object'))) return  // step 6
    if (await uploads.route(route, url, method, send)) return
    const body = req.postData() ? req.postDataJSON() : {}
    const learned = learn(method, url, body)
    if (learned) return send(learned.status, learned.json)

    switch (`${method} ${url.pathname}`) {
      case 'POST /auth/v1/token':
        return send(200, { access_token: JWT, token_type: 'bearer', expires_in: 3600, expires_at: EXP, refresh_token: 'refresh', user: AUTH_USER })
      case 'PUT /auth/v1/user':  // set a password
      case 'GET /auth/v1/user':
        return send(200, AUTH_USER)
      case 'POST /auth/v1/logout':
        return send(204)
      case 'GET /rest/v1/projects':
        return send(200, projects.toSorted((a, b) => a.name.localeCompare(b.name)))
      case 'PATCH /rest/v1/projects': {
        const i = projects.findIndex((p) => p.id === eq(url, 'id'))
        if (i >= 0) projects[i] = { ...projects[i], ...body }
        return send(204)
      }
      case 'DELETE /rest/v1/projects': {
        const id = eq(url, 'id')
        const i = projects.findIndex((p) => p.id === id)
        if (i >= 0) projects.splice(i, 1)
        for (const list of [chats, sources] as { project_id: string }[][]) {
          for (let j = list.length - 1; j >= 0; j--) if (list[j].project_id === id) list.splice(j, 1)
        }
        return send(204)
      }
      case 'POST /rest/v1/rpc/ensure_starter_projects':  // idempotent: seeds once
        store.ensures++
        if (!store.seeded) { store.seeded = true; projects.push(STARTER_PROJECT); sources.push(...lessons(STARTER_PROJECT.id)) }
        return send(204)
      case 'GET /rest/v1/sources': {
        // Like the real table: only named columns (no select=*).
        const cols = url.searchParams.get('select') ?? '*'
        if (cols.split(',').some((c) => !SOURCE_COLUMNS.split(',').includes(c.trim()))) {
          return send(401, { message: `fake-supabase: sources select=${cols} refused` })
        }
        return send(200, sources.filter((x) => x.project_id === eq(url, 'project_id')))
      }
      case 'POST /rest/v1/rpc/hide_source': {
        const row = sources.find((x) => x.id === body.source)
        if (!row) return send(403, { message: 'not allowed' })
        row.hidden_at = now()
        return send(204)
      }
      case 'POST /rest/v1/rpc/restore_starter_sources': {
        const hidden = sources.filter((x) => x.project_id === body.project && x.template_source_id && x.hidden_at)
        hidden.forEach((x) => { x.hidden_at = null })
        return send(200, hidden.length)
      }
      case 'POST /rest/v1/rpc/start_from_template': {
        const tpl = TEMPLATE_PROJECTS[body.slug]
        if (!tpl) return send(403, { message: 'not allowed' })
        const have = projects.find((p) => p.template_id === `tmpl-${body.slug}`)
        if (have) return send(200, have.id)
        const id = `proj-${body.slug}`
        projects.push({ id, name: tpl.name, template_id: `tmpl-${body.slug}`, starter_prompts: tpl.prompts, created_at: now() })
        sources.push(...lessons(id))
        return send(200, id)
      }
      case 'POST /rest/v1/rpc/my_usage':
        return send(200, usage())
      case 'GET /rest/v1/chats':
        if (eq(url, 'id')) {  // getTurnState: one chat's turn_state
          const chat = chats.find((c) => c.id === eq(url, 'id'))
          return chat ? send(200, { turn_state: chat.turn_state }) : send(406, { message: 'no rows' })
        }
        return send(200, chats.filter((c) => c.project_id === eq(url, 'project_id'))
          .filter((c) => !eq(url, 'kind') || (c.kind ?? 'chat') === eq(url, 'kind'))
          .toSorted((a, b) => b.updated_at.localeCompare(a.updated_at)))
      case 'POST /rest/v1/chats': {
        const chat = { id: `chat-${chats.length + 1}`, project_id: body.project_id, title: body.title, updated_at: now(), turn_state: {} }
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
      case 'POST /rest/v1/rpc/join_waitlist':
        return send(204)
      // --- step 7: Delete my account (the clean-up job deletes later; the request is all the browser does) ---
      case 'POST /rest/v1/rpc/delete_my_account':
        if (opts.deleteAccountError) return send(500, { message: opts.deleteAccountError })
        store.deleteRequests++
        return send(204)
      // --- end step 7 ---
      case 'POST /functions/v1/tutor-wake':
        store.wakes++
        return send(200, { woke: opts.woke ?? false })
      case 'POST /functions/v1/tutor-turn': {
        const forced = opts.turn?.(++store.turns)
        if (forced) return send(forced.status, forced.json)
        if (!body.button && store.messagesUsed >= 100) {
          return send(429, { error: 'limit', limit: 'messages', used: store.messagesUsed, max: 100, resets_on: '2027-01-01' })
        }
        store.bodies.push(body)
        const chat = chats.find((c) => c.id === body.chat_id)
        const ord = messages.filter((m) => m.chat_id === body.chat_id).length
        const out = fakeTurn(opts, chat?.turn_state ?? {}, body, ord + 1)
        if (typeof out === 'string') return send(409, { error: out })
        messages.push({ chat_id: body.chat_id, ord, role: 'user', text: body.button ? BUTTON_TEXT[body.button] : body.text },
          { chat_id: body.chat_id, ord: ord + 1, role: 'assistant', text: out.reply })
        if (chat) Object.assign(chat, { updated_at: now(), turn_state: out.state })
        if (!body.button) store.messagesUsed++
        const { mode = 'answer', suggestions = [], quiz_section = null } = out.state
        return send(200, { reply: out.reply, chat_id: body.chat_id, mode, suggestions, quiz_section })
      }
    }
    return send(404, { message: `fake-supabase: no route for ${method} ${url.pathname}` })
  })
  return store
}

// --- Learn (step 4) ---
// Learn sessions (learn-api contract): `learn_chapters`, `start_learn_session`, a Learn chat's row with `learn`, and
// its turns. Learn chats live in the same chats/messages store as plain chats, with kind 'learn'.
type LearnPhase = 'diagnostic' | 'learning' | 'final' | 'mastered'
/** A session that exists before the test starts, on a lesson of PROJECT. */
export type LearnPreset = { lesson: string; phase: LearnPhase; levels: number[]; gaps?: string[][]; goal?: 4 | 5; messages?: [Msg['role'], string][]
  /** Grades of the answers so far; three opening ones when left out. */
  results?: string[]
  /** Which of `results` (from 0) are second tries, and where finished rounds ended; left out: an older session. */
  retries?: number[]; round_ends?: number[] }
type LearnCheck = { subskills: string[]; result: string; kind: string; turn: number; retry?: boolean; retry_due?: boolean }
type LearnState = {
  chapter: string | null; goal_level: 4 | 5; phase: LearnPhase; turn: number
  subskills: { name: string; sections: string[]; level: number; placed: boolean; gaps: string[] }[]
  checks: LearnCheck[]; round_ends?: number[]; events: unknown[]
  question_open: boolean; hint_used: boolean; mastered_at: string | null; review: boolean
  reviews?: { round: number; items: Record<string, unknown>[] }[]
}
type LearnChat = Chat & { kind: 'learn'; learn: LearnState; learn_source_id: string }

export const LEARN_SUBSKILLS = ['Tokens and context', 'Sampling', 'Prompting', 'Context limits']
export const LEARN_DIAGNOSTIC = [
  'What is a token, roughly, and why does it matter for cost?',
  'You set temperature to 0 and still get two different answers to the same prompt. What could explain that?',
  'Why might adding more examples to a prompt make the answer worse?',
]
export const LEARN_QUESTION = 'A long chat starts forgetting its first instructions. What is happening, and what would you change?'
export const LEARN_EASIER = 'That missed it. Smaller step: how many turns fit in the window?'
export const LEARN_EXAMPLE = `Right idea, but not how it gets there.

\`\`\`example
Title: Booking a table with a tool
Case: Someone asks an assistant for a table for two tonight.
1. Model: replies with a request for the booking tool, because it can't act itself.
2. App: checks the request and runs the tool.
3. App: adds the result to the conversation and calls the model again.
So: the model asks, and the app acts. [LLM Fundamentals › Tool use](https://example.com/llm)
\`\`\`

An assistant is asked to cancel an order. What happens between the request and the reply?`
export const LEARN_HINT = 'Hint: count what is in the window by the fortieth turn.'
export const LEARN_TOLD = 'The window is full, so the oldest turns are cut. Now: how would you keep the instructions in?'
export const LEARN_PDF = { name: 'My notes.pdf', chapters: ['1. Caching', '2. Queues'] }
const LEARN_BUTTON_TEXT: Record<string, string> = {
  idk: "I don't know.", hint: 'Give me a hint.', just_tell_me: 'Just tell me.', harder: 'Make it harder.',
  easier: 'Make it easier.', review: 'Review this chapter.',
}
const COUNTED = ['just_tell_me', 'harder', 'easier', 'review']
const DIAGNOSTIC_LEVELS = [2, 1, 3]

function learnState(chapter: string | null, goal: 4 | 5): LearnState {
  return {
    chapter, goal_level: goal, phase: 'diagnostic', turn: 0,
    subskills: LEARN_SUBSKILLS.map((name) => ({ name, sections: [name], level: 0, placed: false, gaps: [] })),
    checks: [], events: [], question_open: false, hint_used: false, mastered_at: null, review: false,
  }
}

function learnView(s: LearnState, hasMessages: boolean) {
  const next = !hasMessages ? 'start' : s.phase === 'mastered' && !s.review ? 'review' : s.question_open ? 'answer' : null
  return {
    phase: s.phase, goal_level: s.goal_level, subskills: s.subskills.map(({ name, level, placed, gaps }) => ({ name, level, placed, gaps })),
    diagnostic_checks: s.checks.filter((c) => c.kind === 'diagnostic').length,
    question_open: s.question_open, hint_used: s.hint_used, next_action: next,
  }
}

/** Where finished rounds ended: every ten checks in a session saved without `round_ends`. */
const roundEnds = (s: LearnState) =>
  s.round_ends ?? Array.from({ length: Math.floor(s.checks.length / 10) }, (_, i) => (i + 1) * 10)

/** Records an answer (learn.py `record_check`): a miss is due a second try; a round ends after 5 questions and theirs. */
function record(s: LearnState, skill: string, result: string, kind: string): LearnCheck {
  const ends = roundEnds(s), last = s.checks.at(-1)
  const check: LearnCheck = { subskills: last?.retry_due ? last.subskills : [skill], result, kind, turn: s.turn,
    ...(last?.retry_due ? { retry: true } : result === 'correct' ? {} : { retry_due: true }) }
  s.checks.push(check)
  const asked = s.checks.slice(ends.at(-1) ?? 0).filter((c) => !c.retry).length
  s.round_ends = asked >= 5 && !check.retry_due ? [...ends, s.checks.length] : ends
  return check
}

/** One Learn turn on `s` (mutated): the reply, or a 409 line. */
function learnTurn(s: LearnState, body: { text?: string; button?: string }): string | { reply: string } {
  const b = body.button
  if (b === 'round_review') {
    const ends = roundEnds(s), round = ends.length
    if (!round || s.reviews?.some((x) => x.round === round)) return 'no finished round is waiting for a review'
    s.reviews = [...(s.reviews ?? []), { round, items: s.checks.slice(ends[round - 2] ?? 0, ends[round - 1]).filter((c) => !c.retry).map((c, i) => ({
      question: `Question ${i + 1} of the chapter?`, reply: c.result === 'wrong' ? "I don't know." : `My answer ${i + 1}`,
      result: c.result, answer: `The real answer ${i + 1}. [LLM Fundamentals › Sampling](https://example.com/llm)`,
      missing: c.result === 'correct' ? '' : 'You left out why it happens.', raised: i === 0,
    })) }]
    return { reply: '' }
  }
  if (b === 'start_over') {
    Object.assign(s, learnState(s.chapter, s.goal_level))
    return { reply: '' }
  }
  if (b === 'review') {
    if (s.phase !== 'mastered') return 'that button is only for Learn sessions'
    Object.assign(s, { review: true, question_open: true, hint_used: false })
    return { reply: LEARN_QUESTION }
  }
  if (s.phase === 'mastered' && !s.review) return 'this chapter is mastered; press Review to practise it again'
  if ((b === 'idk' || b === 'hint') && !s.question_open) return 'no Learn question is open'
  s.turn++
  if (b === 'hint') {
    if (s.hint_used) return 'hint already used for this question'
    s.hint_used = true
    return { reply: LEARN_HINT }
  }
  s.hint_used = false
  s.question_open = true
  if (b === 'just_tell_me') return { reply: LEARN_TOLD }
  if (b === 'harder' || b === 'easier') return { reply: `${b === 'harder' ? 'Harder' : 'Easier'}: ${LEARN_QUESTION}` }
  const diag = s.checks.filter((c) => c.kind === 'diagnostic' && !c.retry).length
  if (s.phase === 'diagnostic') {
    if (s.turn === 1) return { reply: LEARN_DIAGNOSTIC[0] }  // "Let's begin."
    const skill = s.subskills[diag]
    const check = record(s, skill.name, b === 'idk' ? 'wrong' : 'correct', 'diagnostic')
    if (!check.retry) Object.assign(skill, { placed: true, level: b === 'idk' ? 0 : DIAGNOSTIC_LEVELS[diag] })
    if (check.retry_due) return { reply: LEARN_EASIER }
    const next = check.retry ? diag : diag + 1
    if (next < LEARN_DIAGNOSTIC.length) return { reply: LEARN_DIAGNOSTIC[next] }
    s.phase = 'learning'
    s.subskills.forEach((x) => { x.placed = true })
    return { reply: `Here is your starting map. Let's begin with the weakest part. ${LEARN_QUESTION}` }
  }
  // Learning: a typed answer raises the first subskill below the goal; all at the goal → mastered.
  const low = s.subskills.find((x) => x.level < s.goal_level)
  if (low) {
    const check = record(s, low.name, b === 'idk' ? 'wrong' : 'correct', 'practice')
    if (check.retry_due) return { reply: LEARN_EASIER }
    if (!check.retry) low.level++
  }
  if (s.subskills.every((x) => x.level >= s.goal_level)) {
    Object.assign(s, { phase: 'mastered', question_open: false, mastered_at: 'now', review: false })
    return { reply: 'Mastered. Your weakest area was Sampling; review it next week.' }
  }
  return { reply: LEARN_QUESTION }
}

type LearnCtx = {
  chats: Chat[]; messages: Msg[]; sources: Source[]; now: () => string
  store: { messagesUsed: number; bodies: Record<string, unknown>[] }; presets: LearnPreset[]
}

/** The Learn routes; null for anything else (the main switch answers it). */
function fakeLearn({ chats, messages, sources, now, store, presets }: LearnCtx) {
  const learnChats = () => chats.filter((c): c is LearnChat => c.kind === 'learn')
  const has = (id: string) => messages.some((m) => m.chat_id === id)
  const pdfId = (projectId: string) => `${projectId}-pdf-notes`

  function create(projectId: string, sourceId: string, title: string, chapter: string | null, goal: 4 | 5): LearnChat {
    const chat: LearnChat = {
      id: `learn-${chats.length + 1}`, project_id: projectId, title, updated_at: now(), turn_state: {}, kind: 'learn',
      learn: learnState(chapter, goal), learn_source_id: sourceId,
    }
    chats.push(chat)
    return chat
  }
  for (const p of presets) {
    const i = LESSONS.indexOf(p.lesson)
    const chat = create(PROJECT.id, `${PROJECT.id}-src-${i + 1}`, p.lesson, null, p.goal ?? 4)
    chat.learn.subskills.forEach((x, j) => Object.assign(x, { level: p.levels[j] ?? 0, placed: true, gaps: p.gaps?.[j] ?? [] }))
    Object.assign(chat.learn, {
      phase: p.phase, question_open: p.phase !== 'mastered', mastered_at: p.phase === 'mastered' ? now() : null,
      checks: (p.results ?? LEARN_DIAGNOSTIC.map(() => 'correct')).map((result, j) => ({
        subskills: [LEARN_SUBSKILLS[j % LEARN_SUBSKILLS.length]], result, kind: j < 10 ? 'diagnostic' : 'practice', turn: j + 2,
        ...(p.retries?.includes(j) ? { retry: true } : {}) })),
      ...(p.round_ends ? { round_ends: p.round_ends } : {}), turn: (p.results ?? LEARN_DIAGNOSTIC).length + 1,
    })
    p.messages?.forEach(([role, text], ord) => messages.push({ chat_id: chat.id, ord, role, text }))
  }

  function session(sourceId: string, chapter: string | null) {
    const c = learnChats().find((x) => x.learn_source_id === sourceId && x.learn.chapter === chapter)
    if (!c) return null
    const { phase, goal_level, subskills } = learnView(c.learn, true)
    return { chat_id: c.id, phase, goal_level, subskills, updated_at: c.updated_at }
  }

  function chapters(projectId: string) {
    const lessons = sources.filter((x) => x.project_id === projectId && !x.hidden_at && x.status === 'ready')
      .toSorted((a, b) => a.meta.sort_order - b.meta.sort_order)
      .map((x) => ({
        source_id: x.id, source: x.name, kind: x.kind, collection: x.meta.collection, sort_order: x.meta.sort_order,
        chapter: null, words: 1800, session: session(x.id, null),
      }))
    const pdf = LEARN_PDF.chapters.map((chapter) => ({
      source_id: pdfId(projectId), source: LEARN_PDF.name, kind: 'pdf', collection: null, sort_order: null, chapter,
      words: 4200, session: session(pdfId(projectId), chapter),
    }))
    return [...lessons, ...pdf]
  }

  return (method: string, url: URL, body: Record<string, any>): FnReply | null => {
    const route = `${method} ${url.pathname}`
    if (route === 'POST /rest/v1/rpc/learn_chapters') return { status: 200, json: chapters(body.project) }
    if (route === 'POST /rest/v1/rpc/start_learn_session') {
      const have = session(body.source, body.chapter ?? null)
      if (have) return { status: 200, json: have.chat_id }
      const src = sources.find((x) => x.id === body.source)
      const projectId = src?.project_id ?? String(body.source).replace(/-pdf-notes$/, '')
      if (!src && body.source !== pdfId(projectId)) return { status: 403, json: { message: 'not allowed' } }
      return { status: 200, json: create(projectId, body.source, body.chapter ?? src!.name, body.chapter ?? null, body.goal_level).id }
    }
    if (route === 'GET /rest/v1/chats' && url.searchParams.get('select')?.includes('learn')) {
      const c = chats.find((x) => x.id === eq(url, 'id')) as LearnChat | undefined
      if (!c) return { status: 406, json: { message: 'no rows' } }
      return { status: 200, json: {
        id: c.id, title: c.title, kind: c.kind ?? 'chat', learn: c.learn ?? null, turn_state: c.turn_state,
        learn_source_id: c.learn_source_id ?? null,
      } }
    }
    if (route !== 'POST /functions/v1/tutor-turn') return null
    const chat = learnChats().find((c) => c.id === body.chat_id)
    if (!chat) {
      return body.button && !['idk', 'hint', 'end_quiz'].includes(body.button)
        ? { status: 409, json: { error: 'that button is only for Learn sessions' } } : null
    }
    const counted = !body.button || COUNTED.includes(body.button)
    if (counted && store.messagesUsed >= 100) {
      return { status: 429, json: { error: 'limit', limit: 'messages', used: store.messagesUsed, max: 100, resets_on: '2027-01-01' } }
    }
    store.bodies.push(body)
    const out = learnTurn(chat.learn, body)
    if (typeof out === 'string') return { status: 409, json: { error: out } }
    if (body.button === 'start_over') {
      for (let j = messages.length - 1; j >= 0; j--) if (messages[j].chat_id === chat.id) messages.splice(j, 1)
    } else if (body.button !== 'round_review') {
      const ord = messages.filter((m) => m.chat_id === chat.id).length
      messages.push({ chat_id: chat.id, ord, role: 'user', text: body.button ? LEARN_BUTTON_TEXT[body.button] : body.text },
        { chat_id: chat.id, ord: ord + 1, role: 'assistant', text: out.reply })
    }
    chat.updated_at = now()
    if (counted) store.messagesUsed++
    return { status: 200, json: {
      reply: out.reply, chat_id: chat.id, mode: 'learn', suggestions: [], quiz_section: null, learn: learnView(chat.learn, has(chat.id)),
    } }
  }
}
// --- end Learn ---

/** Signs in through the real login form and waits for the dashboard. */
export async function logIn(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Email').fill(USER.email)
  await page.getByLabel('Password').fill('correct horse')
  await page.getByRole('button', { name: 'Log in' }).click()
  await page.waitForURL('/app')
}
