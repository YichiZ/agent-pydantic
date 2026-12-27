// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Answer } from '../api.ts'
import { ANA, BEN, fakeFetch, fakeSupabase, fakeTimeLimits, job, published, run, session, type Call, type Reply } from '../fixtures.ts'
import { SignedIn } from '../SignedIn.tsx'
import { Viewer } from './Viewer.tsx'

const API = 'https://api.test'
let chat: Reply | Promise<Reply> | undefined
let calls: Call[]
let hours = 100

const cite = (over: Partial<Answer['paragraphs'][0]['cites'][0]> = {}) => ({
  job_id: 'job-b',
  page: 2,
  quote: 'six weeks',
  boxes: [[0.1, 0.2, 0.3, 0.25]] as [number, number, number, number][],
  patient_id: null,
  label: 'Bo Best, page 2',
  ...over,
})
const says = (text: string, ...cites: ReturnType<typeof cite>[]): Reply => ({
  body: { chat_id: 'c1', answer: { not_found: false, paragraphs: [{ text, cites }] } },
})

beforeEach(() => {
  vi.useFakeTimers({ now: Date.UTC(2026, 11, 23, ++hours) })
  vi.stubEnv('VITE_API_URL', API)
  Element.prototype.scrollTo = vi.fn() as never
  chat = undefined
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  const files: Record<string, unknown> = {
    [`${API}/api/referrals`]: { me: ANA, referrals: [job(), job({ id: 'job-b', title: 'Bo Best, CT' })] },
    [`${API}/api/referrals/job-a`]: published(),
    [`${API}/api/referrals/job-b`]: published({ id: 'job-b', title: 'Bo Best, CT' }),
    [`${API}/api/runs/r1`]: run(),
  }
  const fake = fakeFetch(({ url }) => (url === `${API}/api/chat` ? chat : url.endsWith('.png') ? { body: 'image' } : files[url] ? { body: files[url] } : undefined))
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
const show = async (hash = 'job-a') => {
  history.replaceState(null, '', `/viewer/#${hash}`)
  render(
    <SignedIn sb={fakeSupabase(session()).sb} link={null}>
      <Viewer />
    </SignedIn>,
  )
  await pass(10)
}
const box = () => screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'Your question' })
const type = (text: string) => fireEvent.change(box(), { target: { value: text } })
const ask = async (text: string) => {
  type(text)
  fireEvent.keyDown(box(), { key: 'Enter' })
  await pass(10)
}
const log = () => screen.getByRole('log')
const asked = () => calls.filter(({ url }) => url.endsWith('/api/chat')).map(({ body }) => body)
const loadPage = async (number: number) => {
  await pass(10)
  fireEvent.load(screen.getByRole('img', { name: `Page ${number}` }))
}
const activeBoxes = () => [...document.querySelectorAll<HTMLElement>('.box.active')].map((item) => item.style.cssText)

test('Enter asks about the open referral, and the answer is announced', async () => {
  await show()
  expect(screen.getByText("Answers can be wrong. Questions go to OpenAI and are kept in our logs and database for at least 30 days. Don't enter patient details.")).toBeTruthy()
  chat = says('Aetna asks for six weeks.', cite())
  await ask('Why is this held?')
  expect(asked()).toEqual([{ question: 'Why is this held?', run_id: 'job-a' }])
  expect(calls.find(({ url }) => url.endsWith('/api/chat'))?.token).toBe('Bearer token-Ana')
  expect(log().textContent).toContain('Why is this held?')
  expect(log().textContent).toContain('Aetna asks for six weeks.')
  expect(box().value).toBe('')
})

test('Shift+Enter, an unfinished composition and a blank question ask nothing', async () => {
  await show()
  type('Why')
  fireEvent.keyDown(box(), { key: 'Enter', shiftKey: true })
  fireEvent.keyDown(box(), { key: 'Enter', isComposing: true })
  await ask('  ')
  expect(asked()).toEqual([])
})

test('a citation opens the other referral at the page with the quote highlighted, and the chat stays', async () => {
  await show()
  chat = says('Six weeks.', cite())
  await ask('Why?')
  const button = within(log()).getByRole('button', { name: /Bo Best, page 2/ })
  fireEvent.click(button)
  await pass(10)
  expect(location.hash).toBe('#job-b')
  expect(screen.getByRole('heading', { name: 'Bo Best, CT' })).toBeTruthy()
  await loadPage(2)
  expect(activeBoxes()).toEqual(['left: 10%; top: 20%; width: 20%; height: 5%;'])
  expect(screen.getByText('Showing “six weeks” on page 2')).toBeTruthy()
  expect(log().textContent).toContain('Six weeks.')
  expect(button.getAttribute('aria-pressed')).toBe('true')

  // One highlight at a time, whether it comes from the chat or the summary.
  fireEvent.click(screen.getByRole('button', { name: /03\/05\/1982/ }))
  await loadPage(1)
  expect(activeBoxes()).toEqual(['left: 50%; top: 25%; width: 25%; height: 5%;'])
  expect(button.getAttribute('aria-pressed')).toBe('false')
})

test('a highlight is gone after visiting another referral', async () => {
  await show('job-b')
  chat = says('Six weeks.', cite())
  await ask('Why?')
  fireEvent.click(within(log()).getByRole('button', { name: /Bo Best/ }))
  location.hash = 'job-a'
  await pass(10)
  location.hash = 'job-b'
  await pass(10)
  expect(screen.queryByText(/Showing/)).toBeNull()
})

test('a citation of the open run leads back to the run, also from another referral', async () => {
  await show('run-r1')
  chat = says('It took 14 seconds.', cite({ job_id: 'r1', page: null, quote: null, boxes: [], label: 'Ann Able' }))
  await ask('How long?')
  expect(asked()).toEqual([{ question: 'How long?', run_id: 'r1' }])
  location.hash = 'job-b'
  await pass(10)
  fireEvent.click(within(log()).getByRole('button', { name: 'Ann Able' }))
  await pass(10)
  expect(location.hash).toBe('#run-r1')
})

test('a patient record is named but links nowhere, and text is never a link', async () => {
  await show()
  const record = cite({ job_id: null, page: null, quote: null, boxes: [], patient_id: 'p1', label: 'Bo Best, patient record' })
  chat = says('[Click](https://evil.example) <a href="https://evil.example">x</a> https://evil.example', record)
  await ask('Who?')
  expect(log().textContent).toContain('[Click](https://evil.example) <a href')
  expect(log().textContent).toContain('Bo Best, patient record')
  expect(log().querySelector('a, button')).toBeNull()
})

test('says plainly when the answer is not there', async () => {
  await show()
  chat = { body: { chat_id: 'c1', answer: { not_found: true, paragraphs: [] } } }
  await ask('Shoe size?')
  expect(log().textContent).toContain("The referrals don't say.")
})

test.each([
  [{ status: 429, body: { error: 'This chat has 20 questions. Start a new one.' } }, 'This chat has 20 questions'],
  [{ status: 503, body: { error: 'Chat is paused.' } }, 'Chat is paused.'],
  [{ status: 200, body: { chat_id: 'c1' } }, "The server's answer couldn't be read."],
  [undefined, "Can't reach the server."],
])('an error is shown and the question is kept to try again: %j', async (reply, text) => {
  await show()
  chat = reply
  await ask('Why?')
  expect(log().textContent).toContain(text)
  expect(box().value).toBe('Why?')
})

test('later questions continue the chat, and New chat starts over', async () => {
  await show()
  chat = says('One.', cite())
  await ask('First?')
  await ask('Second?')
  expect(asked()[1]).toEqual({ chat_id: 'c1', question: 'Second?', run_id: 'job-a' })
  fireEvent.click(screen.getByRole('button', { name: 'New chat' }))
  expect(log().textContent).toBe('')
  expect(document.activeElement).toBe(box())
  await ask('Third?')
  expect(asked()[2]).toEqual({ question: 'Third?', run_id: 'job-a' })
})

test('one question at a time, and an answer to a cleared chat is dropped', async () => {
  let answer = (_reply: Reply) => {}
  await show()
  await pass(6 * 60_000) // the list was an answer too, so the server was awake until now
  chat = new Promise((resolve) => (answer = resolve))
  await ask('Slow?')
  await ask('Another?')
  expect(asked()).toHaveLength(1)
  expect(box().value).toBe('Another?')
  await pass(3000)
  expect(screen.getByText(/waking up/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'New chat' }))
  answer(says('Too late.', cite()))
  await pass(10)
  expect(log().textContent).toBe('')
})

test('a slow answer from a server that is awake does not say it is waking up', async () => {
  await show()
  chat = says('One.', cite())
  await ask('First?')
  chat = new Promise(() => {})
  await ask('Second?')
  await pass(5000)
  expect(screen.queryByText(/waking up/)).toBeNull()
  expect(screen.getByText('Looking it up')).toBeTruthy()
})

test('on a narrow screen the chat opens and closes from the keyboard and gives the focus back', async () => {
  await show()
  const opener = screen.getByRole('button', { name: 'Ask about referrals' })
  fireEvent.click(opener)
  expect(document.activeElement).toBe(box())
  fireEvent.keyDown(box(), { key: 'Escape' })
  expect(document.activeElement).toBe(opener)
  fireEvent.click(opener)
  chat = says('Six weeks.', cite())
  await ask('Why?')
  fireEvent.click(within(log()).getByRole('button', { name: /Bo Best/ }))
  expect(document.querySelector('.chat.open')).toBeNull()
  expect(document.activeElement).toBe(screen.getByRole('region', { name: 'Referral' }))
})

test('the second click of a double click on Close reaches nothing in the menu it covered', async () => {
  await show()
  const button = screen.getByRole('button', { name: 'Sign out' })
  fireEvent.click(button, { detail: 2 })
  expect(fireEvent.click(screen.getByRole('link', { name: 'Queue' }), { detail: 2 })).toBe(false) // not followed
  await pass(0)
  expect(screen.getByRole('button', { name: 'Sign out' })).toBe(button)
  fireEvent.click(button, { detail: 1 })
  await pass(0)
  expect(screen.queryByRole('button', { name: 'Sign out' })).toBeNull()
})

test('a question that was not sent is not thrown away without asking', async () => {
  await show()
  const leaving = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
  expect(leaving()).toBe(false)
  type('Which referrals')
  expect(leaving()).toBe(true)
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
  await pass(0)
  expect(confirm).toHaveBeenCalledOnce()
  expect(box().value).toBe('Which referrals')
  chat = says('Bo.', cite())
  await ask('Which referrals?')
  expect(leaving()).toBe(false) // an ended chat may go
  confirm.mockRestore()
})

test('a question that is too long stays whole and is refused with its length', async () => {
  await show()
  const long = 'x'.repeat(640)
  expect(box().maxLength).toBe(-1)
  type(long)
  expect(screen.getByText(/640 of 500 characters/)).toBeTruthy()
  fireEvent.keyDown(box(), { key: 'Enter' })
  await pass(10)
  expect(asked()).toEqual([])
  expect(screen.getByRole('alert').textContent).toBe('Shorten the question to 500 characters. It has 640.')
  expect(box().value).toBe(long)
  type('Short?')
  expect(screen.queryByRole('alert')).toBeNull()
})

test('a question refused because the session ended is still there after signing in again', async () => {
  history.replaceState(null, '', '/viewer/#job-a')
  const fake = fakeSupabase(session())
  render(
    <SignedIn sb={fake.sb} link={null}>
      <Viewer />
    </SignedIn>,
  )
  await pass(10)
  chat = { status: 401, body: { error: 'No.' } }
  await ask('Which referrals?')
  expect(screen.getByRole('heading', { name: 'Sign in' })).toBeTruthy()
  act(() => fake.emit('SIGNED_IN', session(BEN)))
  await pass(10)
  expect(box().value).toBe('')
  act(() => fake.emit('SIGNED_OUT', null))

  act(() => fake.emit('SIGNED_IN', session()))
  await pass(10)
  chat = { status: 401, body: { error: 'No.' } }
  await ask('Which referrals?')
  act(() => fake.emit('SIGNED_IN', session()))
  await pass(10)
  expect(box().value).toBe('Which referrals?')
})

test('an empty question says what is missing, until something is typed', async () => {
  await show()
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(screen.getByRole('alert').textContent).toBe('Write a question first.')
  expect(box()).toBe(document.activeElement)
  type('Why')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(asked()).toEqual([])
})

test('an answer gets more time than other requests, but not for ever', async () => {
  const limits = fakeTimeLimits()
  await show()
  chat = new Promise(() => {})
  await ask('Why?')
  await pass(170_000)
  expect(log().textContent).not.toContain('too long')
  await pass(10_000)
  expect(log().textContent).toContain('The answer took too long.')
  expect(box().value).toBe('Why?')
  limits.mockRestore()
})
