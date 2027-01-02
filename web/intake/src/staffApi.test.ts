import { afterEach, beforeEach, expect, onTestFinished, test, vi } from 'vitest'
import { getJson } from './api.ts'
import { ANA, BEN, fakeFetch, fakeSupabase, session, type Call } from './fixtures.ts'
import { staffApi } from './staffApi.ts'

const OLD = 'Bearer token-Ana'
const FRESH = session(ANA, 'fresh')
let calls: Call[]
let accepted: string[]

beforeEach(() => {
  vi.stubEnv('VITE_API_URL', 'https://api.example')
  accepted = ['Bearer fresh']
  const fake = fakeFetch(({ token }) =>
    accepted.includes(token ?? '') ? { body: { ok: true } } : { status: 401, body: { error: 'No.' } },
  )
  calls = fake.calls
  vi.stubGlobal('fetch', fake.fetch)
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

const start = () => {
  const fake = fakeSupabase(session())
  const on = { onEnded: vi.fn(), onDenied: vi.fn(), onSession: vi.fn() }
  const refreshed = (next = FRESH) =>
    fake.auth.refreshSession.mockImplementation(async () => {
      fake.emit('TOKEN_REFRESHED', next)
      return { data: { session: next }, error: null }
    })
  return { fake, on, refreshed, api: staffApi(fake.sb, ANA.id, on) }
}
const load = (api: ReturnType<typeof staffApi>, path = '/a') => api.load(path, {})
const tokens = () => calls.map(({ token }) => token)

test('a refused token is refreshed once for all requests, and each is repeated once', async () => {
  const { fake, on, refreshed, api } = start()
  refreshed()
  await Promise.all([load(api, '/a'), load(api, '/b'), api.post('/c', { note: 'x' })])
  expect(fake.auth.refreshSession).toHaveBeenCalledOnce()
  expect(tokens().sort()).toEqual(['Bearer fresh', 'Bearer fresh', 'Bearer fresh', OLD, OLD, OLD].sort())
  expect(calls.filter(({ url }) => url.endsWith('/c')).map(({ body }) => body)).toEqual([{ note: 'x' }, { note: 'x' }])
  expect(on.onEnded).not.toHaveBeenCalled()
})

test('a late refusal of the old token uses the new one that is there already', async () => {
  const { fake, api } = start()
  const late = load(api)
  fake.emit('TOKEN_REFRESHED', FRESH)
  await late
  expect(fake.auth.refreshSession).not.toHaveBeenCalled()
})

test('the session ends when the refresh is refused, or the new token is', async () => {
  const first = start()
  await expect(load(first.api)).rejects.toMatchObject({ status: 401 })
  expect(first.on.onEnded).toHaveBeenCalledWith('token-Ana')
  expect(calls).toHaveLength(1)

  accepted = []
  const second = start()
  second.refreshed()
  await expect(load(second.api)).rejects.toMatchObject({ status: 401 })
  expect(second.on.onEnded).toHaveBeenCalledExactlyOnceWith('fresh')
  expect(calls).toHaveLength(3)
})

test('a refresh that nobody answers keeps the session', async () => {
  const { fake, on, api } = start()
  fake.auth.refreshSession.mockResolvedValue({ data: { session: null }, error: { name: 'AuthRetryableFetchError' } })
  await expect(load(api)).rejects.toThrow(/Can't reach/)
  expect(on.onEnded).not.toHaveBeenCalled()
})

test('nothing is repeated after a sign-out or for another user', async () => {
  const left = start()
  left.fake.auth.refreshSession.mockImplementation(async () => {
    left.fake.emit('SIGNED_OUT', null)
    return { data: { session: null }, error: { name: 'AuthRefreshDiscardedError' } }
  })
  await expect(load(left.api)).rejects.toThrow(/has ended/)

  const other = start()
  other.refreshed(session(BEN, 'fresh'))
  await expect(load(other.api)).rejects.toThrow(/has ended/)
  expect(other.on.onSession).toHaveBeenCalledOnce()
  expect(tokens()).toEqual([OLD, OLD])
})

test('a cancelled request is cancelled in a browser without AbortSignal.any too', () => {
  const any = AbortSignal.any
  onTestFinished(() => void (AbortSignal.any = any))
  Object.assign(AbortSignal, { any: undefined })
  const fetch = vi.fn((_url: string, _init: RequestInit) => new Promise<Response>(() => {}))
  vi.stubGlobal('fetch', fetch)
  const page = new AbortController()
  void getJson('/x', { signal: page.signal })
  const { signal } = fetch.mock.calls[0][1]
  expect(signal?.aborted).toBe(false)
  page.abort()
  expect(signal?.aborted).toBe(true)
})
