// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { App } from './App.tsx'
import type { Review, Task } from './api.ts'
import type { Me } from '../api.ts'
import { ANA, BEN, fakeSupabase, fakeTimeLimits, session, untilAborted } from '../fixtures.ts'
import { SITE_NAME } from '../name.ts'
import { review, RUN, task, taskDetail } from './fixtures.ts'

type Reply = { status?: number; body: unknown }
type Call = { method: string; path: string; body: unknown; token: string | null; signal?: AbortSignal | null }
let replies: Record<string, Reply | Promise<Reply> | undefined>
let calls: Call[]
let hidden = false

beforeEach(() => {
  vi.stubEnv('TZ', 'America/New_York')
  vi.useFakeTimers({ now: new Date('2026-12-25T18:00:00Z') })
  history.replaceState(null, '', '/queue/')
  hidden = false
  vi.spyOn(document, 'visibilityState', 'get').mockImplementation(() => (hidden ? 'hidden' : 'visible'))
  Element.prototype.scrollTo = vi.fn() as never
  let made = 0
  URL.createObjectURL = vi.fn(() => `blob:${++made}`)
  URL.revokeObjectURL = vi.fn()
  vi.stubEnv('VITE_API_URL', 'https://api.example')
  calls = []
  me = ANA
  replies = {}
  vi.stubGlobal('fetch', async (url: string, init: RequestInit = {}) => {
    const path = url.replace('https://api.example', '')
    const method = init.method ?? 'GET'
    const body = init.body ? JSON.parse(String(init.body)) : undefined
    calls.push({ method, path, body, token: new Headers(init.headers).get('Authorization'), signal: init.signal })
    const reply = path.endsWith('.png') && !(path in replies) ? { body: 'image' } : replies[method === 'GET' ? path : `${method} ${path}`]
    if (!reply) throw new TypeError('Failed to fetch')
    const { status = 200, body: answer } = await Promise.race([reply, untilAborted(init.signal)])
    if (init.signal?.aborted) throw new DOMException('aborted', 'AbortError')
    return new Response(JSON.stringify(answer), { status })
  })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

const pass = (ms = 20) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)))
/** Sets what the server knows: the list, and the first task's details. */
let me: Me
const serve = (...tasks: Task[]) => {
  replies['/api/queue'] = { body: { me, tasks } }
  for (const each of tasks) replies[`/api/queue/${each.id}`] = { body: taskDetail(each) }
}
const show = async (hash = '') => {
  if (hash) history.replaceState(null, '', `/queue/#${hash}`)
  render(<App sb={fakeSupabase(session()).sb} link={null} />)
  await pass()
}
const go = async (hash: string) => {
  await act(async () => {
    location.hash = hash
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  })
  await pass()
}
const button = (name: string | RegExp) => screen.getByRole('button', { name })
const click = async (name: string | RegExp) => {
  fireEvent.click(button(name))
  await pass()
}
const rows = () => within(screen.getByRole('list', { name: /^(To do|Mine|Waiting|Done)$/ })).queryAllByRole('listitem').map((row) => row.textContent)
const posts = () => calls.filter(({ method }) => method === 'POST')
const gets = (path: string) => calls.filter((call) => call.method === 'GET' && call.path === path).length
const note = () => screen.getByLabelText<HTMLTextAreaElement>(/How was it settled/)
const write = (value: string) => fireEvent.change(note(), { target: { value } })
const radio = (name: string) => screen.getByRole<HTMLInputElement>('radio', { name })
const checkbox = (name: string) => screen.getByRole<HTMLInputElement>('checkbox', { name })
const date = () => screen.getByLabelText<HTMLInputElement>('Follow up on')
const setDate = (value: string) => fireEvent.change(date(), { target: { value } })
const ASK = "Ask the doctor's office"
const asked = (over: Partial<Review> = {}) =>
  review({ by: BEN, taken_at: '2026-12-25T16:50:00Z', decision: 'ask_office', note: 'Which knee?', decided_at: '2026-12-25T17:00:00Z', follow_up_on: '2026-12-28', agent: 'right', agent_wrong: [], ...over })
const mine = (over: Partial<Task> = {}) => task({ state: 'taken', review: review(), ...over })
const panel = () => screen.getByRole('region', { name: 'Review' })

test('shows the lists with counts, urgent marks and who holds what', async () => {
  serve(
    task({ maybe_urgent: true }),
    task({ id: 'b', title: 'Knee MRI', state: 'taken', review: review({ by: BEN }) }),
    mine({ id: 'c', title: 'Hip MRI' }),
    task({ id: 'd', title: null, event_id: 'fax-d', state: 'done', review: review({ by: BEN, decision: 'approved', note: 'ok', decided_at: '2026-12-25T17:00:00Z' }) }),
  )
  await show()
  expect(screen.getByRole('heading', { level: 1, name: 'Work queue' }).closest('nav')!.textContent).toContain('Referrals that need a decision from you.')
  expect(document.title).toBe(`Work queue - ${SITE_NAME}`)
  expect(calls[0].token).toBe('Bearer token-Ana')
  const [todo, held] = rows()
  expect(todo).toMatch(/Chest CT.*Maybe urgent.*Order is marked STAT.*Take/)
  expect(held).toMatch(/Knee MRI.*Ben, 12 min/)
  expect(held).not.toContain('Take')
  await click('Mine 1')
  expect(rows()).toHaveLength(1)
  expect(rows()[0]).toMatch(/Hip MRI.*You, 12 min/)
  await click('Done 1')
  expect(button('Done 1').getAttribute('aria-pressed')).toBe('true')
  expect(rows()[0]).toMatch(/fax-d.*Approved.*Ben/)
  expect(button('To do 2')).toBeTruthy()
})

test('Take in the list opens the referral and moves the focus to it, and a double click sends one request', async () => {
  serve(task())
  await show()
  let answer = (_reply: Reply) => {}
  replies['POST /api/queue/job-a/take'] = new Promise((resolve) => (answer = resolve))
  fireEvent.click(button('Take Chest CT'))
  fireEvent.click(button('Take Chest CT'))
  await pass()
  expect(posts()).toHaveLength(1)
  expect(posts()[0].body).toEqual({ run: RUN, asked: null })
  serve(mine())
  answer({ body: { task: mine() } })
  await pass()
  await pass()
  expect(location.hash).toBe('#job-a')
  expect(document.activeElement).toBe(screen.getByRole('region', { name: 'Referral' }))
  expect(note()).toBeTruthy()
  expect(button('Mine 1').getAttribute('aria-pressed')).toBe('true')
})

test('a Take that comes too late says who has it and reloads the list', async () => {
  serve(task())
  await show()
  replies['POST /api/queue/job-a/take'] = { status: 409, body: { error: 'Ben has just taken this.' } }
  serve(task({ state: 'taken', review: review({ by: BEN }) }))
  await click('Take Chest CT')
  expect(screen.getByRole('alert').textContent).toBe('Ben has just taken this.')
  expect(screen.getByRole('alert')).toBe(document.activeElement)
  expect(rows()[0]).toContain('Ben, 12 min')
  expect(location.hash).toBe('')
})

test('before Take a referral can be read but not decided', async () => {
  serve(task())
  await show('job-a')
  expect(screen.getByRole('heading', { name: 'Chest CT' })).toBeTruthy()
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  serve(mine())
  replies['POST /api/queue/job-a/take'] = { body: { task: mine() } }
  await click('Take')
  expect(note()).toBe(document.activeElement)
})

test('a decision needs a note, says what it means, and is recorded once', async () => {
  serve(mine())
  await show('job-a')
  expect(panel().textContent).toMatch(/only recorded here/)
  expect(document.getElementById(button('Approve').getAttribute('aria-describedby')!)?.textContent).toMatch(/isn't the insurer's approval/)
  expect(button("Ask the doctor's office")).toBeTruthy()
  write('  ')
  await click('Approve')
  expect(posts()).toEqual([])
  expect(screen.getByRole('alert').textContent).toMatch(/Write a note first/)
  expect(note()).toBe(document.activeElement)

  write(' Order was confirmed ')
  fireEvent.click(radio('Yes'))
  const done = mine({ state: 'done', review: review({ decision: 'approved', note: 'Order was confirmed', decided_at: '2026-12-25T18:00:00Z' }) })
  serve(done)
  replies['POST /api/queue/job-a/decide'] = { body: { task: done } }
  fireEvent.click(button('Approve'))
  fireEvent.click(button('Reject'))
  await pass()
  expect(posts().map(({ body }) => body)).toEqual([
    { run: RUN, decision: 'approved', note: 'Order was confirmed', agent: 'right', agent_wrong: [], follow_up_on: null },
  ])
  expect(panel()).toBe(document.activeElement)
  expect(panel().textContent).toMatch(/Approved by you.*Order was confirmed/)
  expect(within(panel()).getByRole('status').textContent).toMatch(/recorded/)
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(button('Reopen')).toBeTruthy()
})

test("the second click of a double click never presses the button that took the first one's place", async () => {
  serve(mine())
  await show('job-a')
  fireEvent.click(button('Release'), { detail: 2 })
  await pass()
  expect(posts()).toEqual([])
})

test('only the person who decided can reopen', async () => {
  serve(task({ state: 'done', review: review({ by: BEN, decision: 'rejected', note: 'Wrong clinic', decided_at: '2026-12-25T17:00:00Z' }) }))
  await show('job-a')
  expect(panel().textContent).toMatch(/Rejected by Ben.*Wrong clinic/)
  expect(screen.queryByRole('button', { name: 'Reopen' })).toBeNull()
})

test('reopen and release send the run on screen and move the focus', async () => {
  serve(mine({ state: 'done', review: review({ decision: 'rejected', note: 'x', decided_at: '2026-12-25T17:00:00Z' }) }))
  await show('job-a')
  replies['POST /api/queue/job-a/reopen'] = { body: { task: task() } }
  serve(task())
  await click('Reopen')
  expect(posts()[0].body).toEqual({ run: RUN, seen: review().taken_at })
  expect(panel()).toBe(document.activeElement)
  expect(button('Take')).toBeTruthy()
})

test('the history tells what happened before', async () => {
  serve(task())
  replies['/api/queue/job-a'] = {
    body: taskDetail({}, [
      review({ by: BEN, decision: 'approved', note: 'Looked fine', decided_at: '2026-12-25T16:00:00Z', closed_at: '2026-12-25T16:30:00Z', closed_why: 'reopened' }),
      review({ closed_at: '2026-12-25T17:30:00Z', closed_why: 'timed_out' }),
    ]),
  }
  await show('job-a')
  const items = within(screen.getByRole('list', { name: 'History' })).getAllByRole('listitem')
  expect(items[0].textContent).toMatch(/Ben.*Approved.*Looked fine.*Reopened/)
  expect(items[1].textContent).toMatch(/You.*30 minutes/)
})

test('a conflict shows its text, reloads the referral and keeps the note', async () => {
  serve(mine())
  await show('job-a')
  write('called the office')
  fireEvent.click(radio('Yes'))
  serve(task({ state: 'taken', review: review({ by: BEN }) }))
  replies['POST /api/queue/job-a/decide'] = { status: 409, body: { error: 'Ben holds this now.' } }
  await click('Approve')
  expect(screen.getByRole('alert').textContent).toBe('Ben holds this now.')
  expect(panel().textContent).toMatch(/Ben has held this/)
  expect(note().value).toBe('called the office')
  expect(note().readOnly).toBe(true)
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  await click('Discard note')
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(panel()).toBe(document.activeElement)
})

test.each([
  ['the database is down', { status: 503, body: { error: 'Try again soon.' } }, 'Try again soon.'],
  ['there is no network', undefined, "Can't reach the server. Check your connection, then try again."],
])('when %s, everything stays on screen', async (_name, reply, text) => {
  serve(mine())
  await show('job-a')
  write('called the office')
  fireEvent.click(radio('Yes'))
  replies = { 'POST /api/queue/job-a/decide': reply }
  await click('Reject')
  expect(screen.getByRole('alert').textContent).toBe(text)
  expect(note().value).toBe('called the office')
  expect(button('Reject').getAttribute('aria-disabled')).toBe('false')
})

test('a decision that was saved although its answer got lost clears the note', async () => {
  serve(mine())
  await show('job-a')
  write('called the office')
  fireEvent.click(radio('Yes'))
  await click('Approve')
  serve(mine({ state: 'done', review: review({ decision: 'approved', note: 'called the office', decided_at: '2026-12-25T18:00:00Z' }) }))
  replies['POST /api/queue/job-a/decide'] = { status: 409, body: { error: 'You decided this already.' } }
  await click('Approve')
  expect(panel().textContent).toMatch(/Approved by you/)
  expect(screen.queryByRole('textbox')).toBeNull()
})

test('refreshes quietly every 30 s, without touching the note, the focus or the claim', async () => {
  serve(mine())
  await show('job-a')
  note().focus()
  write('half a no')
  const before = note()
  serve(mine(), task({ id: 'b', title: 'Knee MRI' }))
  await pass(30_000)
  expect(gets('/api/queue')).toBe(2)
  expect(button('To do 1')).toBeTruthy()
  expect(gets('/api/queue/job-a')).toBe(1) // asking for the details would keep an abandoned claim alive
  expect(note()).toBe(before)
  expect(document.activeElement).toBe(before)
  expect(before.value).toBe('half a no')
})

test('does not ask while hidden, and asks when it becomes visible', async () => {
  serve(task())
  await show()
  hidden = true
  await pass(120_000)
  expect(gets('/api/queue')).toBe(1)
  hidden = false
  await act(async () => void document.dispatchEvent(new Event('visibilitychange')))
  await pass()
  expect(gets('/api/queue')).toBe(2)
  await pass(30_000)
  expect(gets('/api/queue')).toBe(3)
})

test('a failed quiet refresh keeps the list and says so until it works again', async () => {
  serve(task())
  await show()
  replies['/api/queue'] = undefined
  await pass(30_000)
  expect(screen.getByRole('alert').textContent).toMatch(/Can't reach/)
  expect(rows()).toHaveLength(1)
  serve(task())
  await pass(30_000)
  expect(screen.queryByRole('alert')).toBeNull()
})

test('the open referral follows what others do', async () => {
  serve(task())
  await show('job-a')
  serve(task({ state: 'taken', review: review({ by: BEN }) }))
  await pass(30_000)
  await pass()
  expect(panel().textContent).toMatch(/Ben has held this/)
})

test('losing a claim to the clock is announced, without asking for the details again', async () => {
  serve(mine())
  await show('job-a')
  note().focus()
  await pass(30 * 60_000)
  serve(task())
  await pass(30_000)
  expect(within(panel()).getByRole('status').textContent).toMatch(/no longer hold/)
  expect(gets('/api/queue/job-a')).toBe(1)
  expect(panel()).toBe(document.activeElement)
  expect(button('Take')).toBeTruthy()
})

test('writing for a long time counts as activity', async () => {
  serve(mine())
  await show('job-a')
  write('a')
  expect(gets('/api/queue/job-a')).toBe(1)
  await pass(6 * 60_000)
  write('ab')
  write('abc')
  await pass()
  expect(gets('/api/queue/job-a')).toBe(2)
  expect(note().value).toBe('abc')
})

test('a note waits on its own referral, and only leaving the page asks first', async () => {
  serve(mine(), mine({ id: 'b', title: 'Knee MRI' }))
  await show('job-a')
  const leaving = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
  expect(leaving()).toBe(false)
  write('half')
  expect(leaving()).toBe(true)
  await go('b')
  expect(note().value).toBe('')
  await click('Mine 2')
  expect(rows()[0]).toContain('Unsaved note')
  await go('job-a')
  expect(note().value).toBe('half')
  const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  await click('Sign out')
  expect(note().value).toBe('half')
  await click('Sign out')
  expect(ask).toHaveBeenCalledTimes(2)
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy()
  expect(leaving()).toBe(false)
})

test('page images come with the token, are released, and never show under another referral', async () => {
  serve(task(), task({ id: 'b', title: 'Knee MRI' }))
  await show('job-a')
  expect(calls.find(({ path }) => path === '/api/queue/job-a/pages/1.png')?.token).toBe('Bearer token-Ana')
  expect(screen.getByRole('img', { name: 'Page 1' }).getAttribute('src')).toBe('blob:1')
  let answer = (_reply: Reply) => {}
  replies['/api/queue/b/pages/1.png'] = new Promise((resolve) => (answer = resolve))
  await go('b')
  expect(screen.getByRole('heading', { name: 'Knee MRI' })).toBeTruthy()
  expect(screen.queryByRole('img')).toBeNull()
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:1')
  answer({ body: 'image' })
  await pass()
  expect(screen.getByRole('img', { name: 'Page 1' }).getAttribute('src')).toBe('blob:2')
})

test('a page image that does not load shows the text, and can be tried again', async () => {
  serve(task())
  replies['/api/queue/job-a/pages/1.png'] = { status: 503, body: {} }
  await show('job-a')
  expect(screen.getByText('Text 1')).toBeTruthy()
  replies['/api/queue/job-a/pages/1.png'] = { body: 'image' }
  await click('Try again')
  expect(screen.getByRole('img', { name: 'Page 1' })).toBeTruthy()
})

test('the focus stays in the list when a refresh takes the focused button away', async () => {
  serve(task())
  await show()
  button('Take Chest CT').focus()
  serve(task({ state: 'taken', review: review({ by: BEN }) }))
  await pass(30_000)
  expect(document.activeElement).toBe(screen.getByRole('link', { name: /Chest CT/ }))
})

test('a referral that is not in the queue says so', async () => {
  serve(task())
  replies['/api/queue/nope'] = { status: 404, body: { error: 'This referral is not in the queue.' } }
  await show('nope')
  expect(screen.getByRole('alert').textContent).toBe('This referral is not in the queue.')
  await go('')
  expect(screen.getByRole('heading', { name: 'Work queue' })).toBe(document.activeElement)
})

test("a new run's task never lands on the old summary, so nobody decides on what they haven't seen", async () => {
  serve(mine())
  await show('job-a')
  const next = mine({ run: '2026-12-25T18:00:00Z' })
  replies['/api/queue/job-a'] = undefined // the details can't be loaded again
  replies['POST /api/queue/job-a/release'] = { body: { task: next } }
  await click('Release')
  write('Called them')
  fireEvent.click(radio('Yes'))
  await click('Approve')
  expect(posts().at(-1)?.body).toMatchObject({ run: RUN })
})

test('a new PDF gets a new image', async () => {
  serve(mine())
  const first = taskDetail(mine())
  const withHash = (hash: string) => ({
    ...first,
    job: { ...first.job, pages: first.job.pages.map((page) => ({ ...page, image_url: `/api/queue/job-a/pages/${page.page}.png?v=${hash}` })) },
  })
  for (const page of [1, 2]) for (const hash of ['a', 'b']) replies[`/api/queue/job-a/pages/${page}.png?v=${hash}`] = { body: 'image' }
  replies['/api/queue/job-a'] = { body: withHash('a') }
  await show('job-a')
  replies['/api/queue/job-a'] = { body: withHash('b') }
  await click('Refresh referral')
  expect(gets('/api/queue/job-a/pages/1.png?v=a')).toBe(1)
  expect(gets('/api/queue/job-a/pages/1.png?v=b')).toBe(1)
})

test('a note survives an ended session, but only for the same user', async () => {
  serve(mine())
  history.replaceState(null, '', '/queue/#job-a')
  const fake = fakeSupabase(session())
  render(<App sb={fake.sb} link={null} />)
  await pass()
  write('Called them')
  fireEvent.click(radio('Yes'))
  replies['POST /api/queue/job-a/decide'] = { status: 401, body: { error: 'Your session has ended. Sign in again.' } }
  await click('Approve')
  expect(screen.getByRole('button', { name: 'Sign in' })).toBeTruthy()
  await act(async () => fake.emit('SIGNED_IN', session()))
  await pass()
  expect(note().value).toBe('Called them')
  await act(async () => fake.emit('SIGNED_IN', session(BEN)))
  await go('job-a')
  expect(document.body.textContent).not.toContain('Called them')
})

test('Waiting lists the soonest follow-up first, with its date and who asked, and no Take', async () => {
  serve(
    task({ id: 'late', title: 'Hip MRI', state: 'waiting', review: asked({ by: ANA, follow_up_on: '2027-01-04' }) }),
    task({ id: 'soon', title: 'Knee MRI', state: 'waiting', review: asked() }),
  )
  await show()
  expect(within(screen.getByRole('group', { name: 'Choose a list' })).getAllByRole('button').map((tab) => tab.textContent)).toEqual(
    ['To do 0', 'Mine 0', 'Waiting 2', 'Done 0'],
  )
  expect(screen.getByText(/Nothing to do/).textContent).toMatch(/waiting/)
  await click('Waiting 2')
  expect(rows()[0]).toMatch(/Knee MRI.*Mon, Dec 28.*marked by Ben/)
  expect(rows()[1]).toMatch(/Hip MRI.*Mon, Jan 4, 2027.*marked by you/)
  expect(screen.queryByRole('button', { name: /^Take/ })).toBeNull()
})

test('the empty lists say what is true', async () => {
  serve()
  await show()
  await click('Waiting 0')
  expect(screen.getByText("No referral is waiting for a doctor's office.")).toBeTruthy()
  await click('Done 0')
  expect(screen.getByText('Nothing is approved or rejected yet.')).toBeTruthy()
})

test('a due follow-up is marked in To do and can be taken there', async () => {
  serve(task({ review: asked() }), task({ id: 'b', title: 'Knee MRI' }))
  await show()
  expect(rows()[0]).toContain('Follow-up due')
  expect(rows()[1]).not.toContain('Follow-up due')
  expect(button('Take Chest CT')).toBeTruthy()
})

test.each([
  ['waiting', BEN, /Take it now if the office has answered/],
  ['waiting', ANA, /Take it now if the office has answered/],
  ['todo', BEN, /The follow-up date has come/],
] as const)('a %s referral that %o asked about shows the question and can be taken', async (state, by, sentence) => {
  const before = asked({ by })
  serve(task({ state, review: before }))
  await show('job-a')
  const text = panel().textContent
  expect(text).toMatch(by === ANA ? /ask the doctor's office by you, Dec 25/ : /ask the doctor's office by Ben, Dec 25/)
  expect(text).toMatch(/Which knee\?.*The agent was right\..*Mon, Dec 28/)
  expect(text).toMatch(sentence)
  expect(text).not.toMatch(/Nobody holds/)
  expect(screen.queryByRole('button', { name: 'Reopen' })).toBeNull()
  serve(mine())
  const closed = { ...before, closed_at: '2026-12-25T18:00:00Z', closed_why: 'followed_up' as const }
  replies['/api/queue/job-a'] = { body: taskDetail(mine(), [closed]) }
  replies['POST /api/queue/job-a/take'] = { body: { task: mine() } }
  await click('Take')
  expect(posts()[0].body).toEqual({ run: RUN, asked: before.taken_at })
  expect(note()).toBe(document.activeElement)
  expect(screen.getByRole('list', { name: 'History' }).textContent).toMatch(/Which knee\?.*Mon, Dec 28.*Taken again to follow up/)
})

test('a due referral that someone else took and released loads its history again', async () => {
  serve(task({ review: asked({ by: ANA }) }))
  await show('job-a')
  serve(task())
  await pass(30_000)
  await pass()
  expect(gets('/api/queue/job-a')).toBe(2)
  expect(panel().textContent).toMatch(/Nobody holds/)
})

test('a decision asks for what is missing, one thing at a time, and moves the focus there', async () => {
  serve(mine())
  await show('job-a')
  expect(screen.getAllByRole<HTMLInputElement>('radio').some(({ checked }) => checked)).toBe(false)
  expect(screen.queryByRole('checkbox')).toBeNull()
  expect(screen.getByRole('group', { name: 'Was the agent right?' })).toBeTruthy()
  setDate('')
  const refused = async (text: RegExp, focused: HTMLElement) => {
    await click(ASK)
    expect(screen.getByRole('alert').textContent).toMatch(text)
    expect(document.activeElement).toBe(focused)
    expect(posts()).toEqual([])
  }
  await refused(/Write a note first/, note())
  write('Which knee?')
  await refused(/whether the agent was right/, radio('Yes'))
  fireEvent.click(radio('No'))
  expect(screen.getByRole('group', { name: 'What was wrong?' })).toBeTruthy()
  await refused(/what was wrong/, checkbox('Patient'))
  fireEvent.click(checkbox('Exam'))
  await refused(/follow-up date from Sat, Dec 26 to Thu, Mar 25/, date())
  setDate('2026-12-25')
  await refused(/follow-up date/, date())
  setDate('2027-03-26')
  await refused(/follow-up date/, date())

  // Only asking the office needs the date.
  await click('Reject')
  expect(posts().map(({ body }) => body)).toEqual([
    { run: RUN, decision: 'rejected', note: 'Which knee?', agent: 'wrong', agent_wrong: ['exam'], follow_up_on: null },
  ])
})

test.each([
  ['Approve', 'approved', null],
  [ASK, 'ask_office', '2026-12-28'],
  ['Reject', 'rejected', null],
])('%s sends the whole answer', async (name, decision, follow_up_on) => {
  serve(mine())
  await show('job-a')
  write('Which knee?')
  fireEvent.click(radio('No'))
  const wrong = ['Something else', "It didn't need a person", 'Urgency', 'Missing document', 'Insurance rule', 'Exam', 'Patient']
  for (const each of wrong) fireEvent.click(checkbox(each))
  fireEvent.click(checkbox('Exam'))
  await click(name)
  expect(posts()[0].body).toEqual({
    run: RUN,
    decision,
    note: 'Which knee?',
    agent: 'wrong',
    agent_wrong: ['patient', 'insurance', 'documents', 'urgency', 'not_needed', 'other'],
    follow_up_on,
  })
})

test.each([
  ['Yes', 'right'],
  ["Can't tell yet", 'unsure'],
])('%s after ticking boxes sends nothing as wrong', async (name, agent) => {
  serve(mine())
  await show('job-a')
  write('Which knee?')
  fireEvent.click(radio('No'))
  fireEvent.click(checkbox('Exam'))
  fireEvent.click(radio(name))
  expect(screen.queryByRole('checkbox')).toBeNull()
  setDate('2027-03-25')
  await click(ASK)
  expect(posts()[0].body).toMatchObject({ agent, agent_wrong: [], follow_up_on: '2027-03-25' })
})

test.each([
  ['three days ahead', 'America/New_York', '2026-12-21T18:00:00Z', '2026-12-24', '2026-12-22', '2027-03-21'],
  ['Monday for a Saturday', 'America/New_York', '2026-12-23T18:00:00Z', '2026-12-28', '2026-12-24', '2027-03-23'],
  ['Monday for a Sunday', 'America/New_York', '2026-12-24T18:00:00Z', '2026-12-28', '2026-12-25', '2027-03-24'],
  ["the clinic's day late in the evening", 'America/New_York', '2026-12-26T03:00:00Z', '2026-12-28', '2026-12-26', '2027-03-25'],
  ["the clinic's day to someone far east", 'Asia/Manila', '2026-12-28T18:00:00Z', '2026-12-31', '2026-12-29', '2027-03-28'],
  ["the clinic's day to someone further west", 'America/Los_Angeles', '2026-12-29T05:30:00Z', '2027-01-01', '2026-12-30', '2027-03-29'],
])('suggests %s', async (_name, zone, now, suggested, min, max) => {
  vi.stubEnv('TZ', zone)
  vi.setSystemTime(new Date(now))
  serve(mine())
  await show('job-a')
  expect([date().value, date().min, date().max]).toEqual([suggested, min, max])
})

test('a cleared date stays cleared', async () => {
  serve(mine())
  await show('job-a')
  setDate('')
  expect(date().value).toBe('')
  await pass(30_000)
  expect(date().value).toBe('')
})

test('the page says that the employee has to contact the office', async () => {
  serve(mine())
  await show('job-a')
  expect(panel().textContent).toMatch(/Nobody is contacted.*call or fax the doctor's office yourself/)
})

const fill = () => {
  write('Which knee?')
  fireEvent.click(radio('No'))
  fireEvent.click(checkbox('Exam'))
  setDate('2027-01-05')
}
const expectFilled = () =>
  expect([note().value, radio('No').checked, checkbox('Exam').checked, checkbox('Patient').checked, date().value]).toEqual(
    ['Which knee?', true, true, false, '2027-01-05'],
  )

test('everything half-entered waits on its own referral, and is gone once saved', async () => {
  serve(mine(), mine({ id: 'b', title: 'Knee MRI' }))
  await show('job-a')
  fill()
  await go('b')
  expect(radio('No').checked).toBe(false)
  expect(date().value).toBe('2026-12-28')
  await go('job-a')
  expectFilled()
  const waiting = task({ state: 'waiting', review: asked({ by: ANA, agent: 'wrong', agent_wrong: ['exam'], follow_up_on: '2027-01-05' }) })
  replies['POST /api/queue/job-a/decide'] = { body: { task: waiting } }
  serve(waiting)
  await click(ASK)
  expect(panel().textContent).toMatch(/The agent was wrong about: exam\..*Tue, Jan 5/)
  expect(panel()).toBe(document.activeElement)
  replies['POST /api/queue/job-a/take'] = { body: { task: mine() } }
  serve(mine())
  await click('Take')
  expect([note().value, radio('No').checked, date().value]).toEqual(['', false, '2026-12-28'])
})

test('everything half-entered survives an ended session', async () => {
  serve(mine())
  history.replaceState(null, '', '/queue/#job-a')
  const fake = fakeSupabase(session())
  render(<App sb={fake.sb} link={null} />)
  await pass()
  fill()
  replies['POST /api/queue/job-a/decide'] = { status: 401, body: { error: 'Your session has ended. Sign in again.' } }
  await click('Approve')
  await act(async () => fake.emit('SIGNED_IN', session()))
  await pass()
  expectFilled()
})

test('everything half-entered survives a conflict, hidden until the referral is taken again', async () => {
  serve(mine())
  await show('job-a')
  fill()
  serve(task())
  replies['POST /api/queue/job-a/decide'] = { status: 409, body: { error: 'Your claim has ended.' } }
  await click('Approve')
  expect(screen.getByRole('alert').textContent).toBe('Your claim has ended.')
  expect(note().readOnly).toBe(true)
  expect(screen.queryByRole('radio')).toBeNull()
  expect(screen.queryByRole('checkbox')).toBeNull()
  expect(screen.queryByLabelText('Follow up on')).toBeNull()
  replies['POST /api/queue/job-a/take'] = { body: { task: mine() } }
  serve(mine())
  await click('Take')
  expectFilled()
})

test('answers without a note ask before leaving too, as long as the referral is held', async () => {
  serve(mine())
  await show('job-a')
  const leaving = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
  expect(leaving()).toBe(false)
  fireEvent.click(radio('Yes'))
  expect(leaving()).toBe(true)
  const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
  await click('Sign out')
  expect(ask).toHaveBeenCalledOnce()
  expect(radio('Yes').checked).toBe(true)
  serve(task()) // the answers are hidden then, so nobody could discard them
  await click('Refresh referral')
  expect(leaving()).toBe(false)
  serve(mine())
  await click('Refresh referral')
  await go('')
  await click('Mine 1')
  expect(rows()[0]).not.toContain('Unsaved note')
})

test('nothing can be changed while a decision is on its way', async () => {
  serve(mine())
  await show('job-a')
  fill()
  replies['POST /api/queue/job-a/decide'] = new Promise(() => {})
  await click(ASK)
  expect(note().readOnly).toBe(true)
  expect(radio('Yes').matches(':disabled')).toBe(true)
  expect(checkbox('Exam').matches(':disabled')).toBe(true)
  expect(date().disabled).toBe(true)
})

test('a server refusal is shown beside the buttons and keeps the answer', async () => {
  serve(mine())
  await show('job-a')
  fill()
  replies['POST /api/queue/job-a/decide'] = { status: 422, body: { error: 'Choose a later date.' } }
  await click(ASK)
  expect(screen.getByRole('alert').textContent).toBe('Choose a later date.')
  expectFilled()
})

test.each([
  ['right', [], 'The agent was right.'],
  ['unsure', [], "Couldn't tell whether the agent was right."],
  ['wrong', ['patient', 'exam'], 'The agent was wrong about: patient, exam.'],
] as const)('done and history say in words that the agent was %s', async (agent, wrong, line) => {
  const decided = review({ by: BEN, decision: 'approved', note: 'ok', decided_at: '2026-12-25T17:00:00Z', agent, agent_wrong: [...wrong] })
  const opened = task({ state: 'done', review: decided })
  serve(opened)
  const past = { ...decided, taken_at: '2026-12-25T10:00:00Z', closed_why: 'reopened' as const }
  replies['/api/queue/job-a'] = { body: taskDetail(opened, [past]) }
  await show('job-a')
  expect(within(panel()).getByText(line)).toBeTruthy()
  expect(within(screen.getByRole('list', { name: 'History' })).getByText(line)).toBeTruthy()
})

test('an answer about the agent is about one run, so a new run asks again and keeps the note', async () => {
  serve(mine())
  await show('job-a')
  write('Called them')
  fireEvent.click(screen.getByRole('radio', { name: 'No' }))
  fireEvent.click(screen.getByRole('checkbox', { name: 'Patient' }))
  serve(mine({ run: '2026-12-25T18:00:00Z' }))
  await click('Refresh referral')
  expect(note().value).toBe('Called them')
  expect(screen.getByRole<HTMLInputElement>('radio', { name: 'No' }).checked).toBe(false)
  fireEvent.click(screen.getByRole('radio', { name: 'No' }))
  expect(screen.getByRole<HTMLInputElement>('checkbox', { name: 'Patient' }).checked).toBe(false)
})

const decidedByBen = () => review({ by: BEN, decision: 'rejected', note: 'Wrong clinic', decided_at: '2026-12-25T17:00:00Z' })

test.each([
  ['Release', "Release Ben's task", task({ state: 'taken', review: review({ by: BEN }) })],
  ['Reopen', "Reopen Ben's decision", task({ state: 'done', review: decidedByBen() })],
])("%s of somebody else's work is a manager's button that names them", async (verb, name, theirs) => {
  serve(theirs)
  await show('job-a')
  expect(screen.queryByRole('button', { name: new RegExp(verb) })).toBeNull()
  cleanup()

  me = { ...ANA, role: 'manager' }
  serve(theirs)
  await show('job-a')
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull() // nobody decides what they don't hold
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(document.getElementById(button(name).getAttribute('aria-describedby')!)?.textContent).toMatch(/history will show your name/)
  replies[`POST /api/queue/job-a/${verb.toLowerCase()}`] = { body: { task: task() } }
  serve(task())
  await click(name)
  expect(posts().map(({ body }) => body)).toEqual([{ run: RUN, seen: theirs.review?.taken_at }])
  expect(panel()).toBe(document.activeElement)
  expect(button('Take')).toBeTruthy()
})

test("a manager's own task and decision keep the plain buttons", async () => {
  me = { ...ANA, role: 'manager' }
  serve(mine())
  await show('job-a')
  expect(button('Release')).toBeTruthy()
  expect(screen.queryByRole('button', { name: /Release .* task/ })).toBeNull()
})

test('someone who is no longer a manager is told so, and the page stays open without the button', async () => {
  const held = task({ state: 'taken', review: review({ by: BEN }) })
  me = { ...ANA, role: 'manager' }
  serve(held)
  await show('job-a')
  me = ANA
  serve(held)
  replies['POST /api/queue/job-a/release'] = { status: 409, body: { error: 'Ben has taken this.' } }
  await click("Release Ben's task")
  expect(screen.getByRole('alert').textContent).toBe('Ben has taken this.')
  expect(screen.queryByRole('button', { name: "Release Ben's task" })).toBeNull()
  expect(panel().textContent).toMatch(/Ben has held this/)
})

test('the history names who released or reopened it, unless it was the person themself', async () => {
  const closed = (over: Partial<Review>) => review({ by: BEN, closed_at: '2026-12-25T17:30:00Z', ...over })
  serve(task())
  replies['/api/queue/job-a'] = {
    body: taskDetail({}, [
      closed({ taken_at: '2026-12-25T14:00:00Z', closed_why: 'released', closed_by: { id: 'user-cy', name: 'Cy' } }),
      closed({ taken_at: '2026-12-25T13:00:00Z', closed_why: 'reopened', closed_by: ANA }),
      closed({ taken_at: '2026-12-25T12:00:00Z', closed_why: 'released', closed_by: BEN }),
    ]),
  }
  await show('job-a')
  const items = within(screen.getByRole('list', { name: 'History' })).getAllByRole('listitem').map((item) => item.textContent)
  expect(items[0]).toContain('Released by Cy, Dec 25')
  expect(items[1]).toContain('Reopened by you, Dec 25')
  expect(items[2]).toContain('Released, Dec 25')
})

test.each([
  ['?list=mine', 'Mine 1'],
  ['?list=waiting', 'Waiting 0'],
  ['?list=done', 'Done 0'],
  ['?list=toString', 'To do 0'],
  ['', 'To do 0'],
])('/queue/%s opens the list %s', async (query, name) => {
  history.replaceState(null, '', `/queue/${query}`)
  serve(mine())
  await show()
  expect(button(name).getAttribute('aria-pressed')).toBe('true')
})

test('a newer review than the one on screen is not touched, and the message comes with what is true now', async () => {
  me = { ...ANA, role: 'manager' }
  serve(task({ state: 'taken', review: review({ by: BEN }) }))
  await show('job-a')
  const newer = task({ state: 'done', review: decidedByBen() })
  serve(newer)
  replies['POST /api/queue/job-a/release'] = { status: 409, body: { error: 'Ben has already decided this.' } }
  await click("Release Ben's task")
  expect(screen.getByRole('alert').textContent).toBe('Ben has already decided this.')
  expect(button("Reopen Ben's decision")).toBeTruthy()
  await pass(30_000) // a quiet refresh that changes nothing leaves it there to read
  expect(screen.getByRole('alert')).toBeTruthy()
  serve(task())
  await pass(30_000)
  await pass()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(button('Take')).toBeTruthy()
})

test('refreshing the referral clears an old error', async () => {
  serve(mine())
  await show('job-a')
  await click('Approve')
  expect(screen.getByRole('alert').textContent).toMatch(/Write a note first/)
  await click('Refresh referral')
  expect(screen.queryByRole('alert')).toBeNull()
})

test('a task that a manager released while its holder was typing says who did it, and keeps the note', async () => {
  serve(mine())
  await show('job-a')
  await pass(6 * 60_000)
  write('called the office')
  await pass()
  serve(task())
  const released = review({ closed_at: '2026-12-25T18:06:00Z', closed_why: 'released', closed_by: { id: 'user-cy', name: 'Cy' } })
  replies['/api/queue/job-a'] = { body: taskDetail({}, [released]) }
  await pass(30_000)
  await pass()
  expect(within(panel()).getByRole('status').textContent).toMatch(/no longer hold/)
  expect(screen.getByRole('list', { name: 'History' }).textContent).toContain('Released by Cy')
  expect(note().value).toBe('called the office')
})

test('the chosen list stays in the address, also behind an open referral', async () => {
  history.replaceState(null, '', '/queue/?list=todo')
  serve(mine())
  await show()
  const entries = history.length
  await click('Mine 1')
  expect(location.pathname + location.search).toBe('/queue/?list=mine')
  expect(history.length).toBe(entries)
  await go('job-a')
  expect(location.search + location.hash).toBe('?list=mine#job-a')
  cleanup() // a reload
  await show('')
  await go('')
  expect(button('Mine 1').getAttribute('aria-pressed')).toBe('true')
})

test('a note that is too long stays whole and is refused with its length', async () => {
  serve(mine())
  await show('job-a')
  const long = 'é'.repeat(1034)
  expect(note().maxLength).toBe(-1)
  write(`${long}  `)
  fireEvent.click(radio('Yes'))
  expect(panel().textContent).toContain('1034 of 1000 characters')
  await click('Approve')
  expect(posts()).toEqual([])
  expect(screen.getByRole('alert').textContent).toMatch(/Shorten the note to 1000 characters/)
  expect(note()).toBe(document.activeElement)
  expect(note().value).toBe(`${long}  `)
  write('😀'.repeat(1000)) // the server counts characters, not halves of them
  await click('Approve')
  expect(posts()).toHaveLength(1)
})

test('Back and Forward change the list and the open referral together', async () => {
  history.replaceState(null, '', '/queue/?list=done')
  serve(mine())
  await show()
  const pressed = () => screen.getByRole('button', { pressed: true }).textContent
  const travel = async (steps: number) => {
    history.go(steps)
    await pass(50)
  }
  await go('job-a')
  write('called the office')
  await go('')
  await click('Waiting 0')
  await travel(-1)
  expect(location.search + location.hash).toBe('?list=done#job-a')
  expect(note().value).toBe('called the office')
  expect(pressed()).toBe('Done 0')
  await travel(1)
  expect(location.search + location.hash).toBe('?list=waiting')
  expect(screen.queryByRole('region', { name: 'Review' })).toBeNull()
  expect(pressed()).toBe('Waiting 0')
})

test('the list also marks a referral whose answers are not saved', async () => {
  serve(mine())
  await show('job-a')
  fireEvent.click(radio('Yes'))
  await go('')
  await click('Mine 1')
  expect(rows()[0]).toContain('Unsaved answers')
  await go('job-a')
  write('called')
  await go('')
  expect(rows()[0]).toContain('Unsaved note')
})

test.each([
  ['the list', '', 'nav'],
  ['another referral', 'b', '.pane'],
])('an action that fails after the user went to %s says so there, with the name', async (_where, hash, place) => {
  serve(mine(), mine({ id: 'b', title: 'Knee MRI' }))
  await show('job-a')
  let answer = (_reply: Reply) => {}
  replies['POST /api/queue/job-a/release'] = new Promise((resolve) => (answer = resolve))
  await click('Release')
  await go(hash)
  answer({ status: 409, body: { error: 'Ben has already decided this.' } })
  await pass()
  const alert = screen.getByRole('alert')
  expect(alert.textContent).toBe('Chest CT: Ben has already decided this.')
  expect(alert.closest(place)).toBeTruthy()
  await click(hash ? 'Refresh referral' : 'Refresh')
  expect(screen.queryByRole('alert')).toBeNull()
})

test('a failure is not lost when the user left the referral and came back', async () => {
  serve(mine())
  await show('job-a')
  let answer = (_reply: Reply) => {}
  replies['POST /api/queue/job-a/release'] = new Promise((resolve) => (answer = resolve))
  await click('Release')
  await go('')
  await go('job-a')
  answer({ status: 503, body: { error: 'Try again soon.' } })
  await pass()
  expect(screen.getByRole('alert').textContent).toBe('Chest CT: Try again soon.')
})

test('a note on a referral that has left the queue can still be found, read and discarded', async () => {
  serve(mine())
  await show('job-a')
  write('called the office')
  await go('')
  serve()
  replies['/api/queue/job-a'] = { status: 404, body: { error: 'This referral is not in the queue.' } }
  await pass(30_000)
  const link = within(screen.getByRole('region', { name: 'Notes not saved' })).getByRole('link', { name: 'Chest CT' })
  expect(link.getAttribute('href')).toBe('#job-a')
  await go('job-a')
  expect(screen.getByRole('alert').textContent).toMatch(/not in the queue/)
  expect(note().value).toBe('called the office')
  expect(note().readOnly).toBe(true)
  const leaving = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
  expect(leaving()).toBe(true)
  await click('Discard note')
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(screen.getByRole('region', { name: 'Referral' })).toBe(document.activeElement)
  expect(leaving()).toBe(false)
  await go('')
  expect(screen.queryByRole('region', { name: 'Notes not saved' })).toBeNull()
})

test('going back moves the focus to the row that was open, or to the heading if it has left this list', async () => {
  serve(task(), task({ id: 'b', title: 'Knee MRI' }))
  await show()
  await go('b')
  expect(screen.getByRole('region', { name: 'Referral' })).toBe(document.activeElement)
  await go('')
  expect(screen.getByRole('link', { name: /Knee MRI/ })).toBe(document.activeElement)
  await go('b')
  serve(task())
  await pass(30_000)
  await go('')
  expect(screen.getByRole('heading', { name: 'Work queue' })).toBe(document.activeElement)
})

test('an action without an answer ends, says that it may have been saved, and holds up no other referral', async () => {
  fakeTimeLimits()
  serve(mine(), mine({ id: 'b', title: 'Knee MRI' }))
  await show('job-a')
  replies['POST /api/queue/job-a/release'] = new Promise(() => {})
  await click('Release')
  const status = () => within(panel()).getByRole('status').textContent
  expect(status()).toBe('Saving')
  await go('b')
  expect(status()).toBe('')
  replies['POST /api/queue/b/release'] = { body: { task: task({ id: 'b', title: 'Knee MRI' }) } }
  await click('Release')
  expect(posts()).toHaveLength(2)
  await go('job-a')
  expect(status()).toBe('Saving')
  await pass(30_000)
  expect(status()).toBe('')
  expect(screen.getByRole('alert').textContent).toMatch(/Chest CT: .*may have been saved.*refresh before you try again/)
  expect(button('Release').getAttribute('aria-disabled')).toBe('false')
})

test('a list or a referral that never loads says so', async () => {
  fakeTimeLimits()
  replies['/api/queue'] = new Promise(() => {})
  await show()
  await pass(30_000)
  expect(screen.getByRole('alert').textContent).toMatch(/took too long.*Try again/)
})

test("after asking the doctor's office the page says that the call is still to be made", async () => {
  serve(mine())
  await show('job-a')
  fill()
  const waiting = task({ state: 'waiting', review: asked({ by: ANA, taken_at: review().taken_at }) })
  serve(waiting)
  replies['POST /api/queue/job-a/decide'] = { body: { task: waiting } }
  await click(ASK)
  expect(within(panel()).getByRole('status').textContent).toBe('Recorded. Now call or fax the office yourself.')
})

test('what was said about an action goes when somebody else changes the referral', async () => {
  serve(mine())
  await show('job-a')
  replies['POST /api/queue/job-a/release'] = { body: { task: task() } }
  serve(task())
  await click('Release')
  const status = () => within(panel()).getByRole('status').textContent
  await pass(30_000)
  expect(status()).toMatch(/Anyone can take it/)
  serve(task({ state: 'taken', review: review({ by: BEN }) }))
  await pass(30_000)
  await pass()
  expect(panel().textContent).toMatch(/Ben has held this/)
  expect(status()).toBe('')
})

test('an error beside the buttons, and a field with one, are scrolled into view', async () => {
  const scrolled: Element[] = []
  Element.prototype.scrollIntoView = function (this: Element) {
    scrolled.push(this)
  }
  serve(mine())
  await show('job-a')
  replies['POST /api/queue/job-a/release'] = { status: 503, body: { error: 'Try again soon.' } }
  await click('Release')
  expect(scrolled).toEqual([screen.getByRole('alert')])
  await click('Approve')
  expect(scrolled[1]).toBe(note())
  await go('')
  await click('Mine 1')
  await go('job-a')
  await go('')
  expect(scrolled.at(-1)).toBe(screen.getByRole('link', { name: /Chest CT/ }))
  Reflect.deleteProperty(Element.prototype, 'scrollIntoView')
})
