// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ANA, detail, fakeFetch, fakeSupabase, job, newRun, published, run, session, type Call, type Reply } from '../fixtures.ts'
import { SignedIn } from '../SignedIn.tsx'
import { Viewer } from './Viewer.tsx'

const API = 'https://api.test'
const RUN = `GET ${API}/api/runs/r1`
const START = `POST ${API}/api/runs`
let replies: Record<string, Reply | Promise<Reply> | undefined>
let calls: Call[]
let hours = 0

beforeEach(() => {
  // Each test starts hours after the last, so no server is still awake from it.
  vi.useFakeTimers({ now: Date.UTC(2026, 11, 23, ++hours) })
  vi.stubEnv('VITE_API_URL', `${API}/`)
  history.replaceState(null, '', '/viewer/#job-a')
  Element.prototype.scrollTo = vi.fn() as never
  replies = {
    [`GET ${API}/api/referrals`]: { body: { me: ANA, referrals: [job()] } },
    [`GET ${API}/api/referrals/job-a`]: { body: published() },
  }
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  const fake = fakeFetch(({ method, url }) => replies[`${method} ${url}`] ?? (url.endsWith('.png') ? { body: 'image' } : undefined))
  calls = fake.calls
  vi.stubGlobal('fetch', fake.fetch)
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const go = async (hash: string) => {
  location.hash = hash
  await pass(10)
}
const show = async (hash = 'job-a') => {
  history.replaceState(null, '', `/viewer/#${hash}`)
  render(
    <SignedIn sb={fakeSupabase(session()).sb} link={null}>
      <Viewer />
    </SignedIn>,
  )
  await pass(10)
}
const runButton = () => screen.getByRole('button', { name: 'Run it again' })
const steps = () =>
  within(screen.getByRole('list', { name: 'Steps' }))
    .getAllByRole('listitem')
    .map((item) => item.textContent)
const polls = () => calls.filter(({ url }) => url.endsWith('/api/runs/r1')).length

test('the local viewer has no menu, no run button and no chat', async () => {
  vi.stubEnv('VITE_API_URL', '')
  replies = { 'GET /api/jobs': { body: [job()] }, 'GET /api/jobs/job-a': { body: detail() } }
  render(<Viewer />)
  await pass(10)
  expect(screen.queryByRole('navigation', { name: 'Pages of this site' })).toBeNull()
  expect(screen.getByRole('heading', { name: 'Ann Able, MRI knee' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Run it again' })).toBeNull()
  expect(screen.queryByText(/Ask about referrals/)).toBeNull()
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(calls.every(({ url }) => url.startsWith('/api/jobs'))).toBe(true)
})

test('running a sample again opens the run at its own address and shows its steps until it ends', async () => {
  replies[START] = { status: 202, body: { id: 'r1' } }
  replies[RUN] = { body: newRun() }
  await show()
  expect(screen.getByText(/real agent.*about 45 seconds.*asleep/)).toBeTruthy()
  fireEvent.click(runButton())
  await pass(10)
  expect(calls.find(({ method }) => method === 'POST')?.body).toEqual({ event_id: 'fax-a' })
  expect(location.hash).toBe('#run-r1')
  expect(document.activeElement).toBe(screen.getByRole('region', { name: 'Referral' }))
  expect(screen.getByRole('heading', { name: 'Ann Able, MRI knee' })).toBeTruthy() // the published name, until it has its own
  expect(steps()).toEqual(['○Read the fax waiting', '○Check the referral waiting', '○Save the result waiting'])
  expect(screen.queryByText(/Refresh to check again/)).toBeNull()

  const { steps: done } = run()
  replies[RUN] = {
    body: run({
      status: 'in_progress',
      decision: null,
      title: null,
      markdown: null,
      citations: [],
      steps: [done[0], { ...done[1], status: 'in_progress', seconds: null }, { ...done[2], status: 'pending', seconds: null }],
    }),
  }
  await pass(1500)
  expect(steps()).toEqual(['✓Read the fax done 3 s', '…Check the referral working', '○Save the result waiting'])
  await pass(10)
  expect(screen.getByRole('img', { name: 'Page 1' }).getAttribute('src')).toBe('blob:x')
  expect(calls.find(({ url }) => url === `${API}/api/runs/r1/pages/1.png`)?.token).toBe('Bearer token-Ana')
  expect(screen.queryByRole('link', { name: 'See the published result' })).toBeNull()

  replies[RUN] = { body: run() }
  await pass(1500)
  expect(steps()).toEqual(['✓Read the fax done 3 s', '✓Check the referral done 14 s', '✓Save the result done under 1 s'])
  expect(screen.getByRole('region', { name: 'Outcome' }).textContent).toContain('Ready')
  expect(screen.getByRole('link', { name: 'See the published result' }).getAttribute('href')).toBe('#job-a')
  const asked = polls()
  await pass(10_000)
  expect(polls()).toBe(asked)
})

test.each(['failed', 'cancelled'] as const)('polling stops when the run is %s', async (status) => {
  replies[RUN] = { body: newRun({ status, error: 'The model timed out.' }) }
  await show('run-r1')
  expect(screen.getByText('The model timed out.')).toBeTruthy()
  await pass(10_000)
  expect(polls()).toBe(1)
})

test("a run's address opens it after a reload, and leaving it stops the polling", async () => {
  replies[RUN] = { body: newRun() }
  await show('run-r1')
  expect(steps()).toHaveLength(3)
  await pass(1500)
  expect(polls()).toBe(2)
  await go('job-a')
  await pass(10_000)
  expect(polls()).toBe(2)
  expect(runButton()).toBeTruthy()
})

test.each([
  ['the network fails', undefined, "Can't reach the server. Reconnecting."],
  ['the server errors', { status: 502, body: null }, 'The server has a problem. Trying again.'],
  ['Google has no free server', { status: 429, body: null }, 'The server is busy. Trying again.'],
])('polling carries on when %s, and says why', async (_name, broken, text) => {
  replies[RUN] = { body: newRun() }
  await show('run-r1')
  replies[RUN] = broken
  await pass(1500)
  expect(screen.getByText((shown) => shown.startsWith(text))).toBeTruthy()
  expect(steps()).toHaveLength(3)
  replies[RUN] = { body: run() }
  await pass(1500)
  expect(screen.queryByText((shown) => shown.startsWith(text))).toBeNull()
  expect(steps()[2]).toContain('done')
})

test('an unknown run says so and is not asked for again', async () => {
  replies[RUN] = { status: 404, body: { error: 'No such run.' } }
  await show('run-r1')
  expect(screen.getByRole('alert').textContent).toBe('No such run.')
  await pass(10_000)
  expect(polls()).toBe(1)
})

test.each([
  [429, 'You have used your 5 runs for today.'],
  [503, 'Runs are paused.'],
])('a refused run (%i) shows the reason', async (status, error) => {
  replies[START] = { status, body: { error } }
  await show()
  fireEvent.click(runButton())
  await pass(10)
  expect(screen.getByRole('alert').textContent).toBe(error)
  expect(location.hash).toBe('#job-a')
  expect(runButton().getAttribute('aria-disabled')).toBe('false')
})

test('says the server is waking up after 3 seconds, and a second click starts nothing', async () => {
  let answer = (_reply: Reply) => {}
  replies[START] = new Promise((resolve) => (answer = resolve))
  replies[RUN] = { body: newRun() }
  await show()
  await pass(6 * 60_000) // the list was an answer too, so the server was awake until now
  fireEvent.click(runButton())
  await pass(2900)
  expect(screen.queryByText(/waking up/)).toBeNull()
  await pass(200)
  expect(screen.getByText(/waking up/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Starting' }))
  expect(calls.filter(({ method }) => method === 'POST')).toHaveLength(1)
  answer({ status: 202, body: { id: 'r1' } })
  await pass(10)
  expect(location.hash).toBe('#run-r1')
})

test('a run that starts after the visitor moved on does not pull them back', async () => {
  let answer = (_reply: Reply) => {}
  replies[START] = new Promise((resolve) => (answer = resolve))
  replies[`GET ${API}/api/referrals/job-b`] = { body: published({ id: 'job-b' }) }
  await show()
  fireEvent.click(runButton())
  await go('job-b')
  answer({ status: 202, body: { id: 'r1' } })
  await pass(10)
  expect(location.hash).toBe('#job-b')
})

test('the run and every question about it carry the token, and nothing comes from the open addresses', async () => {
  replies[START] = { status: 202, body: { id: 'r1' } }
  replies[RUN] = { body: run() }
  await show()
  expect(screen.getByText('Ana')).toBeTruthy()
  fireEvent.click(runButton())
  await pass(20)
  expect(polls()).toBe(1)
  expect(calls.every(({ token }) => token === 'Bearer token-Ana')).toBe(true)
  expect(calls.filter(({ url }) => url.includes('/api/jobs'))).toEqual([])
  expect(calls.filter(({ url }) => url.endsWith('.png')).length).toBeGreaterThan(0)
})

test('a session that ends while a run is followed stops it and leaves nothing on screen', async () => {
  replies[RUN] = { body: run({ status: 'in_progress' }) }
  await show('run-r1')
  expect(screen.getByRole('heading', { name: 'Ann Able, MRI knee' })).toBeTruthy()
  replies[RUN] = { status: 401, body: { error: 'No.' } }
  await pass(1500)
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy()
  expect(document.body.textContent).not.toContain('Ann Able')
  const asked = calls.length
  await pass(20_000)
  expect(calls).toHaveLength(asked)
  expect(location.hash).toBe('#run-r1')
})

test('an empty list does not tell staff to use a command', async () => {
  replies[`GET ${API}/api/referrals`] = { body: { me: ANA, referrals: [] } }
  history.replaceState(null, '', '/viewer/')
  render(
    <SignedIn sb={fakeSupabase(session()).sb} link={null}>
      <Viewer />
    </SignedIn>,
  )
  await pass(10)
  expect(screen.getByText('No referrals yet.')).toBeTruthy()
  expect(document.querySelector('code')).toBeNull()
  expect(screen.getByRole('heading', { name: 'Referrals' })).toBe(document.activeElement)
})

test('an answer that is not from the server says what to do', async () => {
  replies[`GET ${API}/api/referrals`] = { status: 503, body: null }
  await show()
  expect(screen.getByText(/didn't answer properly \(503\)\. Try again in a minute/)).toBeTruthy()
})

test('a failed run tells what is true of a run, and can be run again', async () => {
  replies[RUN] = { body: run({ status: 'failed', decision: null, markdown: null, citations: [], error: 'Out of time.' }) }
  await show('run-r1')
  const outcome = screen.getByRole('region', { name: 'Outcome' })
  expect(outcome.textContent).toMatch(/This run failed.*published result hasn't changed/)
  expect(outcome.textContent).not.toMatch(/could not be read|by hand/)
  replies[START] = { status: 202, body: { id: 'r2' } }
  replies[`GET ${API}/api/runs/r2`] = { body: newRun({ id: 'r2' }) }
  fireEvent.click(runButton())
  await pass(10)
  expect(calls.find(({ method }) => method === 'POST')?.body).toEqual({ event_id: 'fax-a' })
  expect(location.hash).toBe('#run-r2')
  expect(screen.queryByRole('button', { name: 'Run it again' })).toBeNull()
})

test('opening a referral moves the focus to it, and going back moves it to its row, after a run too', async () => {
  replies[RUN] = { body: run() }
  await show('')
  const row = () => screen.getByRole('link', { name: /Ann Able/ })
  expect(screen.getByRole('heading', { level: 1, name: 'Referrals' })).toBe(document.activeElement)
  row().focus()
  await go('job-a')
  expect(screen.getByRole('region', { name: 'Referral' })).toBe(document.activeElement)
  await go('run-r1')
  await go('')
  expect(row()).toBe(document.activeElement)
})

test('one main part on every view', async () => {
  await show('')
  expect(screen.getByRole('main').contains(screen.getByRole('link', { name: /Ann Able/ }))).toBe(true)
  await go('job-a')
  expect(screen.getByRole('main').contains(screen.getByRole('region', { name: 'Referral' }))).toBe(true)
  expect(screen.getByRole('heading', { level: 1, name: 'Referral' })).toBeTruthy() // the list and its heading are hidden then
})
