import { afterEach, expect, test, vi } from 'vitest'
import { authFetch } from './authFetch.ts'

afterEach(() => {
  vi.unstubAllGlobals()
})
const REFRESH = 'https://auth.example/auth/v1/token?grant_type=refresh_token'
const SIGN_IN = 'https://auth.example/auth/v1/token?grant_type=password'
const answer = (status: number) => vi.stubGlobal('fetch', async () => new Response('{}', { status }))

test.each([429, 500, 503])('a refresh answered with %i says nothing about the session, so it must not end it', async (status) => {
  answer(status)
  await expect(authFetch(REFRESH)).rejects.toThrow(TypeError)
  expect((await authFetch(SIGN_IN)).status).toBe(status)
})

test('a refused refresh is passed on', async () => {
  answer(400)
  expect((await authFetch(REFRESH)).status).toBe(400)
})

test('a request that nobody answers ends', async () => {
  const timeout = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(AbortSignal.abort(new DOMException('late', 'TimeoutError')))
  vi.stubGlobal('fetch', async (_url: string, init: RequestInit) => init.signal?.throwIfAborted())
  await expect(authFetch(SIGN_IN)).rejects.toThrow('late')
  timeout.mockRestore()
})

test("the refusal of a link's token doesn't tell supabase-js to remove the saved session", async () => {
  vi.stubGlobal('fetch', async () => new Response('{"error_code":"session_not_found"}', { status: 403 }))
  const refusal = await authFetch('https://auth.example/auth/v1/user', { method: 'GET' })
  expect([refusal.status, await refusal.json()]).toEqual([403, {}])
})
