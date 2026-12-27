// @vitest-environment jsdom
import { expect, test } from 'vitest'
import { takeLink } from './link.ts'

const at = (url: string) => {
  history.replaceState(null, '', url)
  return takeLink()
}

test('takes the tokens out of the address, without a history entry to go back to', () => {
  const entries = history.length
  const link = at('/queue/#access_token=abc&expires_in=3600&refresh_token=def&token_type=bearer&type=recovery')
  expect(link).toEqual({ kind: 'tokens', access_token: 'abc', refresh_token: 'def' })
  expect(location.pathname + location.search + location.hash).toBe('/queue/')
  expect(history.length).toBe(entries)
})

test.each(['#access_token=abc&refresh_token=def&type=magiclink', '#access_token=abc&refresh_token=def', '#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid', '?error=server_error'])(
  'a refused link is told apart and removed: %s',
  (refused) => {
    expect(at(`/queue/${refused}`)).toEqual({ kind: 'broken' })
    expect(location.search + location.hash).toBe('')
  },
)

test("leaves a referral's address alone", () => {
  expect(at('/queue/#job-a')).toBeNull()
  expect(location.hash).toBe('#job-a')
})
