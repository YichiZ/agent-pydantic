import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { vi } from 'vitest'
import type { Job, JobDetail, Me, Person, Run } from './api.ts'

// Made-up referrals for the tests.
export const job = (over: Partial<Job> = {}): Job => ({
  id: 'job-a',
  event_id: 'fax-a',
  source: 'fax',
  received_at: '2026-12-21T08:12:00-05:00',
  status: 'completed',
  decision: 'ready',
  title: 'Ann Able, MRI knee',
  action: 'schedule the exam',
  error: null,
  ...over,
})

export const detail = (over: Partial<JobDetail> = {}): JobDetail => ({
  ...job(),
  sender: { fax: '+1-555-0142', email: null },
  recipient: 'Northside Imaging',
  seconds: 11.5,
  cost_usd: 0.0048,
  started_at: '2026-12-21T09:00:00Z',
  markdown: '**Next action:** call.\n\n## Patient\n- DOB: ["03/05/1982"](#cite-0)\n- Member ID: ["AET1"](#cite-1)\n',
  citations: [
    { page: 1, quote: '03/05/1982', found: true, boxes: [[0.5, 0.25, 0.75, 0.3]] },
    {
      page: 2,
      quote: 'AET1',
      found: true,
      boxes: [
        [0.1, 0.2, 0.3, 0.25],
        [0.1, 0.3, 0.2, 0.35],
      ],
    },
  ],
  pages: [
    { page: 1, text: 'DOB: 03/05/1982', image_url: '/api/jobs/job-a/pages/1.png' },
    { page: 2, text: 'Member ID: AET1', image_url: '/api/jobs/job-a/pages/2.png' },
  ],
  ...over,
})

/** A referral as the hosted API gives it to staff. */
export const published = (over: Partial<JobDetail> = {}): JobDetail => {
  const { pages, ...rest } = detail(over)
  return { ...rest, pages: pages.map((page) => ({ ...page, image_url: `/api/referrals/${rest.id}/pages/${page.page}.png` })) }
}

export const run = (over: Partial<Run> = {}): Run => ({
  ...detail({ id: 'r1' }),
  pages: detail().pages.map((page) => ({ ...page, image_url: `/api/runs/r1/pages/${page.page}.png` })),
  steps: [
    { step: 'read', status: 'completed', seconds: 3.1 },
    { step: 'agent', status: 'completed', seconds: 14.4 },
    { step: 'finish', status: 'completed', seconds: 0.2 },
  ],
  ...over,
})

/** A run as the API reports it before the fax is read. */
export const newRun = (over: Partial<Run> = {}): Run =>
  run({
    status: 'pending',
    decision: null,
    title: null,
    action: null,
    source: null,
    received_at: null,
    sender: null,
    recipient: null,
    started_at: null,
    seconds: null,
    markdown: null,
    citations: [],
    pages: [],
    steps: (['read', 'agent', 'finish'] as const).map((step) => ({ step, status: 'pending', seconds: null })),
    ...over,
  })

export type Reply = { status?: number; body: unknown }
export type Call = { method: string; url: string; body: unknown; token: string | null }

/** For a fake `fetch` to race against. */
export const untilAborted = (signal?: AbortSignal | null) =>
  new Promise<never>((_, reject) => signal?.addEventListener('abort', () => reject(signal.reason as Error)))

/** Lets the fake timers run the time limit of a request too. */
export const fakeTimeLimits = () =>
  vi.spyOn(AbortSignal, 'timeout').mockImplementation((ms) => {
    const controller = new AbortController()
    setTimeout(() => controller.abort(new DOMException('Too late', 'TimeoutError')), ms)
    return controller.signal
  })

/** Stands in for `fetch`. `answer` gets each call; undefined means the network failed. */
export function fakeFetch(answer: (call: Call) => Reply | Promise<Reply> | undefined) {
  const calls: Call[] = []
  const fetch = async (url: string, init: RequestInit = {}) => {
    const sent = init.body ? JSON.parse(String(init.body)) : undefined
    const call = { method: init.method ?? 'GET', url, body: sent, token: new Headers(init.headers).get('Authorization') }
    calls.push(call)
    const reply = answer(call)
    if (!reply) throw new TypeError('Failed to fetch')
    const { status = 200, body } = await Promise.race([reply, untilAborted(init.signal)])
    return new Response(JSON.stringify(body), { status })
  }
  return { fetch, calls }
}

// Made-up people for the tests.
export const ANA: Me = { id: 'user-ana', name: 'Ana', role: 'employee' }
export const BEN: Me = { id: 'user-ben', name: 'Ben', role: 'employee' }

export const session = (person: Person = ANA, token = `token-${person.name}`) =>
  ({ access_token: token, refresh_token: 'r', user: { id: person.id, email: `${person.name}@example.com` } }) as Session

/** Stands in for the Supabase client. `emit` changes the session as sign-in, sign-out or another tab would. */
export function fakeSupabase(first: Session | null) {
  let current = first
  const listeners = new Set<(event: string, session: Session | null) => void>()
  const emit = (event: string, next: Session | null) => {
    current = next
    for (const listener of listeners) listener(event, next)
  }
  const auth = {
    onAuthStateChange: vi.fn((listener: (event: string, session: Session | null) => void) => {
      listeners.add(listener)
      void Promise.resolve().then(() => listeners.has(listener) && listener('INITIAL_SESSION', current))
      return { data: { subscription: { unsubscribe: () => listeners.delete(listener) } } }
    }),
    getSession: vi.fn(async (): Promise<unknown> => ({ data: { session: current }, error: null })),
    getUser: vi.fn<(token: string) => Promise<unknown>>(async () => ({ data: { user: session().user }, error: null })),
    refreshSession: vi.fn<() => Promise<unknown>>(async () => ({ data: { session: null }, error: { name: 'AuthApiError', status: 400 } })),
    signInWithPassword: vi.fn<(body: unknown) => Promise<unknown>>(async () => ({ error: null })),
    resetPasswordForEmail: vi.fn<(...args: unknown[]) => Promise<unknown>>(async () => ({ error: null })),
    updateUser: vi.fn<(body: unknown) => Promise<unknown>>(async () => ({ error: null })),
    setSession: vi.fn<(tokens: unknown) => Promise<unknown>>(async () => {
      emit('SIGNED_IN', session())
      return { data: { session: session() }, error: null }
    }),
    admin: { signOut: vi.fn(async (_token: string, _scope: string) => ({ error: null })) },
    signOut: vi.fn(async ({ scope }: { scope: string }): Promise<unknown> => {
      if (scope === 'local') emit('SIGNED_OUT', null)
      return { error: null }
    }),
  }
  return { sb: { auth } as unknown as SupabaseClient, auth, emit }
}
