// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ANA, BEN, fakeFetch, fakeSupabase, session, type Call, type Reply } from '../fixtures.ts'
import { SignedIn } from '../SignedIn.tsx'
import { Dashboard } from './Dashboard.tsx'
import { queries, type Summary } from './data.ts'

let reply: Reply | Promise<Reply> | undefined
let calls: Call[]
let hidden = false

const summary = (over: Partial<Summary> = {}): Summary => ({
  me: ANA,
  now: { todo: 6, urgent: 2, due: 1, mine: 2, taken: 0, waiting: 3, oldest: '2026-12-24T14:00:00Z' },
  week: { referrals: 41, ready: 29, needs_review: 9, missing_docs: 3, decided: 12, median_seconds: 11_400 },
  team: null,
  ...over,
})
const MANAGER = { ...ANA, role: 'manager' as const }
const team = (agent = {}): Summary => ({
  ...summary({ me: MANAGER }),
  team: {
    agent: { right: 9, wrong: 2, unsure: 1, mistakes: [{ what: 'insurance', count: 2 }, { what: 'exam', count: 1 }], ...agent },
    people: [
      { id: ANA.id, name: 'Ana', taken: 2, decided: 7 },
      { id: BEN.id, name: 'Ben', taken: 0, decided: 4 },
    ],
  },
})

beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-25T18:00:00Z') })
  history.replaceState(null, '', '/dashboard/')
  hidden = false
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => (hidden ? 'hidden' : 'visible'))
  vi.stubEnv('VITE_API_URL', 'https://api.example')
  reply = { body: summary() }
  const fake = fakeFetch(() => reply)
  calls = fake.calls
  vi.stubGlobal('fetch', fake.fetch)
})
afterEach(() => {
  cleanup()
  queries.clear()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

const advance = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)))
/** TanStack Query tells React about an answer in a timer of its own, so that needs a second step. */
const pass = async (ms = 20) => {
  await advance(ms)
  await advance(20)
}
const show = async (fake = fakeSupabase(session())) => {
  render(
    <SignedIn sb={fake.sb} link={null}>
      <Dashboard />
    </SignedIn>,
  )
  await pass()
  return fake
}
const section = (name: string) => screen.getByRole('region', { name })
const items = (name: string) =>
  within(section(name))
    .getAllByRole('listitem')
    .map((item) => item.textContent)

test('shows the work, each number linked to its list, and the week', async () => {
  await show()
  expect(calls.map(({ url, token }) => [url, token])).toEqual([['https://api.example/api/dashboard', 'Bearer token-Ana']])
  expect(screen.getByRole('heading', { level: 1, name: 'Dashboard' })).toBe(document.activeElement)
  const links = within(section('Needs you now')).getAllByRole('link')
  expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
    ['6 free to take', '/queue/?list=todo'],
    ['2 maybe urgent', '/queue/?list=todo'],
    ['1 follow-up due', '/queue/?list=todo'],
    ['2 you have taken', '/queue/?list=mine'],
    ["3 waiting for a doctor's office", '/queue/?list=waiting'],
    ['Open the queue', '/queue/'],
  ])
  expect(section('Needs you now').textContent).toContain('Oldest has waited 1 day 4 hours')
  expect(items('Last 7 days')).toEqual(['41 referrals', '29 ready', '9 need review', '3 missing documents'])
  expect(section('Last 7 days').textContent).toContain('Typical time to a decision: 3 h 10 min')
  expect(screen.queryByRole('region', { name: 'Manager only' })).toBeNull()
})

test('says so when there is nothing', async () => {
  reply = {
    body: summary({
      now: { todo: 0, urgent: 0, due: 0, mine: 0, taken: 0, waiting: 0, oldest: null },
      week: { referrals: 0, ready: 0, needs_review: 0, missing_docs: 0, decided: 0, median_seconds: null },
    }),
  }
  await show()
  expect(section('Needs you now').textContent).toContain('Nothing to review')
  expect(section('Needs you now').textContent).not.toMatch(/Oldest|0 /)
  expect(section('Last 7 days').textContent).toContain('No referrals')
  expect(section('Last 7 days').textContent).toContain('Typical time to a decision: Not enough yet')
  expect(within(section('Last 7 days')).queryByRole('list')).toBeNull()
})

test('nothing to review still shows what is held and what waits', async () => {
  reply = { body: summary({ now: { todo: 0, urgent: 0, due: 0, mine: 1, taken: 0, waiting: 2, oldest: null } }) }
  await show()
  expect(section('Needs you now').textContent).toContain('Nothing to review')
  expect(items('Needs you now')).toEqual(['1 you have taken', "2 waiting for a doctor's office"])
})

test('one of each reads right', async () => {
  reply = {
    body: summary({
      now: { todo: 3, urgent: 1, due: 2, mine: 1, taken: 0, waiting: 1, oldest: '2026-12-25T17:59:40Z' },
      week: { referrals: 1, ready: 0, needs_review: 1, missing_docs: 1, decided: 1, median_seconds: null },
    }),
  }
  await show()
  expect(items('Needs you now')[2]).toBe('2 follow-ups due')
  expect(section('Needs you now').textContent).toContain('Oldest has waited under 1 min')
  expect(items('Last 7 days')).toEqual(['1 referral', '0 ready', '1 needs review', '1 missing documents'])
})

test('a manager also sees the agent and the team', async () => {
  reply = { body: team() }
  await show()
  const text = section('Manager only').textContent
  expect(text).toContain('The agent was right in 9 of 11 reviews.')
  expect(text).toContain('Most common mistake: insurance rule (2).')
  expect(text).toContain("In 1 more, the reviewer couldn't tell.")
  expect(text).toMatch(/counts only referrals that a person reviewed/)
  const rows = within(screen.getByRole('table')).getAllByRole('row')
  expect(rows.map((row) => [...row.children].map((cell) => cell.textContent))).toEqual([
    ['Name', 'Taken now', 'Decided in 7 days'],
    ['Ana', '2', '7'],
    ['Ben', '0', '4'],
  ])
  expect(screen.getByText('Ana (manager)')).toBeTruthy()
})

test.each([
  [{ right: 0, wrong: 0, unsure: 0, mistakes: [] }, 'No reviews say yet whether the agent was right.'],
  [{ right: 1, wrong: 0, unsure: 0, mistakes: [] }, 'The agent was right in 1 of 1 review.'],
  [
    { right: 0, wrong: 2, unsure: 0, mistakes: [{ what: 'exam', count: 1 }, { what: 'other', count: 1 }] },
    'Most common mistakes: exam, something else (1 each).',
  ],
])('the agent with %j', async (agent, sentence) => {
  reply = { body: team(agent) }
  await show()
  expect(section('Manager only').textContent).toContain(sentence)
})

test('refreshes each minute and when the tab is shown again, but not while hidden', async () => {
  await show()
  await pass(60_000)
  expect(calls).toHaveLength(2)
  hidden = true
  await pass(180_000)
  expect(calls).toHaveLength(2)
  hidden = false
  await act(async () => void window.dispatchEvent(new Event('visibilitychange', { bubbles: true })))
  await pass()
  expect(calls).toHaveLength(3)
})

test('after a failed refresh the old numbers stay, with a note, until it works again', async () => {
  await show()
  reply = undefined
  await pass(60_000)
  expect(items('Last 7 days')[0]).toBe('41 referrals')
  expect(screen.getByRole('alert').textContent).toMatch(/numbers are from .*Can't reach the server/)
  reply = { body: summary() }
  await pass(60_000)
  expect(screen.queryByRole('alert')).toBeNull()
})

test('a first load that fails says why and can be tried again', async () => {
  reply = { status: 503, body: { error: 'Try again soon.' } }
  await show()
  expect(screen.getByRole('alert').textContent).toBe('Try again soon.')
  expect(screen.queryByRole('region')).toBeNull()
  reply = { body: summary() }
  screen.getByRole('button', { name: 'Try again' }).focus()
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await pass()
  expect(screen.getByRole('heading', { level: 1 })).toBe(document.activeElement)
  expect(section('Needs you now')).toBeTruthy()
})

test('signed out nothing is asked for, and nothing stays on screen or in memory afterwards', async () => {
  const fake = await show(fakeSupabase(null))
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy()
  expect(calls).toEqual([])
  act(() => fake.emit('SIGNED_IN', session()))
  await pass()
  expect(items('Last 7 days')[0]).toBe('41 referrals')
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
  await pass()
  expect(document.body.textContent).not.toMatch(/41|Ana/)
  expect(queries.getQueryCache().getAll()).toEqual([])
})

test("another user never sees the previous user's numbers, nor an answer that comes too late", async () => {
  let late = (_reply: Reply) => {}
  const fake = await show()
  reply = new Promise((resolve) => (late = resolve))
  await pass(60_000)
  reply = new Promise(() => {})
  await act(async () => fake.emit('SIGNED_IN', session(BEN)))
  await pass()
  expect(document.body.textContent).not.toMatch(/41|Ana/)
  late({ body: summary() })
  await pass()
  expect(document.body.textContent).not.toMatch(/41|Ana/)
  expect(calls.at(-1)?.token).toBe('Bearer token-Ben')
})

test.each([
  [6, 2, '2 more held by colleagues'],
  [6, 1, '1 more held by a colleague'],
  [0, 2, '2 held by colleagues'],
])('with %i free to take, what colleagues hold explains the length of the list', async (todo, taken, text) => {
  reply = { body: summary({ now: { todo, urgent: 0, due: 0, mine: 0, taken, waiting: 0, oldest: null } }) }
  await show()
  expect(within(section('Needs you now')).getByRole('link', { name: text }).getAttribute('href')).toBe('/queue/?list=todo')
  expect(section('Needs you now').textContent).not.toContain('Nothing to review')
})
