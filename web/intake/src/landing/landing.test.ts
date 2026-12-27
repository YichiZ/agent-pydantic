// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import html from '../../index.html?raw'
import { SESSION_KEY } from '../site.ts'
import { nextPage } from './nextPage.ts'

const hosted = () => {
  vi.stubEnv('VITE_API_URL', 'https://api.example')
  vi.stubEnv('VITE_SUPABASE_URL', 'https://auth.example')
  vi.stubEnv('VITE_SUPABASE_ANON_KEY', 'key')
}
const at = (address: string) => {
  history.replaceState(null, '', address)
  return nextPage()
}
beforeEach(() => {
  localStorage.clear()
  hosted()
})
afterEach(() => {
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

test('someone without a session stays on the public page', () => {
  expect(at('/')).toBeNull()
  expect(at('/#a=b')).toBeNull()
})

test('a saved session goes on to the dashboard', () => {
  localStorage.setItem(SESSION_KEY, '{}')
  expect(at('/')).toBe('/dashboard/')
})

test('blocked storage shows the public page', () => {
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
    throw new DOMException('blocked', 'SecurityError')
  })
  expect(at('/')).toBeNull()
})

test.each(['#job-a', '#run-r1'])('an old link %s goes to the viewer, with or without a session', (hash) => {
  expect(at(`/${hash}`)).toBe(`/viewer/${hash}`)
  localStorage.setItem(SESSION_KEY, '{}')
  expect(at(`/${hash}`)).toBe(`/viewer/${hash}`)
})

test('the local viewer is all there is without accounts and API, but a half set up site stays public', () => {
  vi.stubEnv('VITE_SUPABASE_URL', '')
  vi.stubEnv('VITE_SUPABASE_ANON_KEY', '')
  expect(at('/')).toBeNull()
  vi.stubEnv('VITE_API_URL', '')
  expect(at('/')).toBe('/viewer/')
})

const page = () => new DOMParser().parseFromString(html, 'text/html')

test('the page can be found, leads to the sign-in, and never links to a hash', () => {
  const landing = page()
  expect(landing.querySelector('meta[name="robots"]')).toBeNull()
  expect(landing.querySelectorAll('h1')).toHaveLength(1)
  const links = [...landing.querySelectorAll('a')]
  expect(links.length).toBeGreaterThan(0)
  expect(links.every((link) => link.textContent === 'Sign in' && link.getAttribute('href') === '/dashboard/')).toBe(true)
  expect(landing.querySelector('form')).toBeNull()
  expect(html).not.toMatch(/https?:/) // nothing from another site
})

test('the page says what is invented, what it does not do, and that no real patients are in it', () => {
  const text = page().body.textContent.replace(/\s+/g, ' ')
  expect(text).toMatch(/invented example/i)
  expect(text).toMatch(/prior authorization/)
  expect(text).toMatch(/It doesn't contact the insurer/)
  expect(text).toMatch(/made-up patients/)
})
