// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { detail, job } from '../fixtures.ts'
import { Viewer } from './Viewer.tsx'

// The local viewer, without accounts.

type Reply = { status?: number; body: unknown }
let replies: Record<string, Reply | Promise<Reply>>

beforeEach(() => {
  vi.useFakeTimers({ now: Date.UTC(2026, 11, 23), toFake: ['Date'] })
  history.replaceState(null, '', '/viewer/')
  Element.prototype.scrollTo = vi.fn() as never
  replies = {}
  vi.stubGlobal('fetch', async (url: string) => {
    const reply = replies[url]
    if (!reply) throw new TypeError('Failed to fetch')
    const { status = 200, body } = await reply
    return new Response(JSON.stringify(body), { status })
  })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const open = (id: string) =>
  act(async () => {
    location.hash = id
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  })
const boxes = () => [...document.querySelectorAll<HTMLElement>('.box.active')]
const faxImage = (page: number) => screen.findByRole('img', { name: `Page ${page}` })

test('lists referrals with their outcome or status, and counts them', async () => {
  replies['/api/jobs'] = {
    body: [
      job(),
      job({ id: 'b', title: 'Bo Best, CT', decision: 'needs_review', source: 'email' }),
      job({ id: 'c', title: 'Cy Cole, CT', decision: 'needs_review' }),
      job({ id: 'd', event_id: 'fax-d', title: null, status: 'failed', decision: null, error: 'boom' }),
    ],
  }
  render(<Viewer />)
  const ann = await screen.findByRole('link', { name: /Ann Able/ })
  expect(ann.textContent).toMatch(/Ready.*Fax.*Dec 21, 8:12/)
  expect(screen.getByRole('link', { name: /Bo Best/ }).textContent).toMatch(/Needs review.*Email/)
  expect(screen.getByRole('link', { name: /fax-d/ }).textContent).toContain('Failed')
  const counts = within(screen.getByRole('list', { name: 'Totals' })).getAllByRole('listitem')
  expect(counts.map((item) => item.textContent)).toEqual([
    '1 Ready',
    '2 Needs review',
    '0 Missing documents',
    '1 Failed',
  ])
})

test('a date in another year says which', async () => {
  replies['/api/jobs'] = { body: [job({ received_at: '2025-12-31T23:30:00-05:00' })] }
  render(<Viewer />)
  expect((await screen.findByRole('link', { name: /Ann Able/ })).textContent).toContain('Dec 31, 2025, 11:30')
})

test('opens the referral in the URL and shows its outcome, action and first page', async () => {
  history.replaceState(null, '', '/viewer/#job-a')
  replies['/api/jobs'] = { body: [job()] }
  replies['/api/jobs/job-a'] = { body: detail() }
  render(<Viewer />)
  expect(await screen.findByRole('heading', { name: 'Ann Able, MRI knee' })).toBeTruthy()
  const outcome = screen.getByRole('region', { name: 'Outcome' })
  expect(outcome.textContent).toContain('Ready')
  expect(outcome.textContent).toContain('Schedule the exam')
  expect((await faxImage(1)).getAttribute('src')).toBe('/api/jobs/job-a/pages/1.png')
  expect(screen.getByRole('link', { name: /Ann Able/ }).getAttribute('aria-current')).toBe('page')
})

test('clicking a citation switches page and draws its boxes', async () => {
  replies['/api/jobs'] = { body: [job()] }
  replies['/api/jobs/job-a'] = { body: detail() }
  render(<Viewer />)
  await open('job-a')
  fireEvent.load(await faxImage(1))
  fireEvent.click(screen.getByRole('button', { name: /AET1/ }))
  fireEvent.load(await faxImage(2))
  expect(boxes().map((box) => box.style.cssText)).toEqual([
    'left: 10%; top: 20%; width: 20%; height: 5%;',
    'left: 10%; top: 30%; width: 10%; height: 5%;',
  ])
  expect(Element.prototype.scrollTo).toHaveBeenCalled()
  expect(screen.getByRole('button', { name: 'Page 2' }).getAttribute('aria-current')).toBe('page')
})

test('clicking a quote that was not found opens the page it cites and says so', async () => {
  const [first, second] = detail().citations
  replies['/api/jobs'] = { body: [job()] }
  replies['/api/jobs/job-a'] = { body: detail({ citations: [first, { ...second, found: false, boxes: [] }] }) }
  render(<Viewer />)
  await open('job-a')
  fireEvent.click(await screen.findByRole('button', { name: /Not found on page 2/ }))
  fireEvent.load(await faxImage(2))
  expect(boxes()).toEqual([])
  expect(screen.getByRole('status').textContent).toMatch(/not found on page 2/i)
})

test('a citation of a page that does not exist keeps the current page', async () => {
  const [first, second] = detail().citations
  replies['/api/jobs'] = { body: [job()] }
  replies['/api/jobs/job-a'] = { body: detail({ citations: [first, { ...second, page: 9, found: false, boxes: [] }] }) }
  render(<Viewer />)
  await open('job-a')
  fireEvent.click(await screen.findByRole('button', { name: /Not found on page 9/ }))
  expect(await faxImage(1)).toBeTruthy()
  expect(screen.getByRole('status').textContent).toContain('There is no page 9')
})

test('a referral without images shows its text with the quote marked', async () => {
  const typed = detail({ pages: [{ page: 1, text: 'Ref 103/05/19820 DOB:\n03/05/1982 (M)', image_url: null }] })
  typed.citations = [{ page: 1, quote: 'DOB: 03/05/1982', found: true, boxes: [] }]
  replies['/api/jobs'] = { body: [job()] }
  replies['/api/jobs/job-a'] = { body: typed }
  render(<Viewer />)
  await open('job-a')
  expect(await screen.findByText(/page image is not available/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: /03\/05\/1982/ }))
  expect(document.querySelector('mark')?.textContent).toBe('DOB:\n03/05/1982')
})

test('a referral that ran again starts with no quote chosen', async () => {
  replies['/api/jobs'] = { body: [job()] }
  replies['/api/jobs/job-a'] = { body: detail() }
  render(<Viewer />)
  await open('job-a')
  fireEvent.click(await screen.findByRole('button', { name: /AET1/ }))
  expect(screen.getByRole('status').textContent).toContain('AET1')
  replies['/api/jobs/job-a'] = { body: detail({ started_at: '2026-12-21T10:00:00Z' }) }
  fireEvent.click(screen.getAllByRole('button', { name: 'Refresh' })[0])
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe(''))
})

test('a page image that fails to load falls back to the text', async () => {
  replies['/api/jobs'] = { body: [job()] }
  replies['/api/jobs/job-a'] = { body: detail() }
  render(<Viewer />)
  await open('job-a')
  fireEvent.error(await faxImage(1))
  expect(screen.getByText(/image of page 1 didn't load/)).toBeTruthy()
  expect(screen.getByText('DOB: 03/05/1982')).toBeTruthy()
  screen.getByRole('button', { name: 'Try again' }).focus()
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(screen.getByRole('region', { name: 'Page 1 content' })).toBe(document.activeElement)
  expect(await faxImage(1)).toBeTruthy()
})

test('a slow answer for one patient never shows under another', async () => {
  let answerSlow = (() => {}) as (reply: Reply) => void
  replies['/api/jobs'] = { body: [job(), job({ id: 'job-b', title: 'Bo Best, CT' })] }
  replies['/api/jobs/job-a'] = new Promise((resolve) => (answerSlow = resolve))
  replies['/api/jobs/job-b'] = { body: detail({ id: 'job-b', title: 'Bo Best, CT' }) }
  render(<Viewer />)
  await open('job-a')
  await open('job-b')
  expect(await screen.findByRole('heading', { name: 'Bo Best, CT' })).toBeTruthy()
  await act(async () => answerSlow({ body: detail() }))
  expect(screen.queryByRole('heading', { name: 'Ann Able, MRI knee' })).toBeNull()
  expect(screen.getByRole('heading', { name: 'Bo Best, CT' })).toBeTruthy()
})

test('the previous patient disappears as soon as another is opened', async () => {
  replies['/api/jobs'] = { body: [job(), job({ id: 'job-b', title: 'Bo Best, CT' })] }
  replies['/api/jobs/job-a'] = { body: detail() }
  replies['/api/jobs/job-b'] = new Promise(() => {})
  render(<Viewer />)
  await open('job-a')
  await screen.findByRole('heading', { name: 'Ann Able, MRI knee' })
  await open('job-b')
  expect(screen.queryByRole('heading', { name: 'Ann Able, MRI knee' })).toBeNull()
  expect(screen.queryByRole('img')).toBeNull()
  expect(screen.getByText('Loading referral')).toBeTruthy()
})

test('a failed referral shows its error', async () => {
  const failed = { status: 'failed', decision: null, title: null, error: 'The model timed out' } as const
  replies['/api/jobs'] = { body: [job(failed)] }
  replies['/api/jobs/job-a'] = { body: detail({ ...failed, markdown: null, citations: [] }) }
  render(<Viewer />)
  await open('job-a')
  expect(await screen.findByText('The model timed out')).toBeTruthy()
})

test('an empty list gives the command that adds referrals', async () => {
  replies['/api/jobs'] = { body: [] }
  render(<Viewer />)
  expect(await screen.findByText('uv run python -m agents.intake run agents/intake/events/*.pdf')).toBeTruthy()
})

test("shows the server's error, and Refresh recovers", async () => {
  replies['/api/jobs'] = { status: 503, body: { error: "The database can't be reached" } }
  render(<Viewer />)
  expect((await screen.findByRole('alert')).textContent).toContain("The database can't be reached")
  replies['/api/jobs'] = { body: [job()] }
  fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  expect(await screen.findByRole('link', { name: /Ann Able/ })).toBeTruthy()
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
})

test("shows the server's error for one referral, and a plain message when nothing answers", async () => {
  replies['/api/jobs/job-a'] = { status: 404, body: { error: 'No referral with this id' } }
  render(<Viewer />)
  await open('job-a')
  expect(await screen.findByText('No referral with this id')).toBeTruthy()
  expect(await screen.findByText(/Can't reach the referral server/)).toBeTruthy()
})

test('the row of the referral that a link opened is scrolled into view, in the list only', async () => {
  history.replaceState(null, '', '/viewer/#job-b')
  replies['/api/jobs'] = { body: [job(), job({ id: 'job-b', title: 'Bo Best, CT' })] }
  replies['/api/jobs/job-b'] = { body: detail({ id: 'job-b' }) }
  const place = (top: number, bottom: number) => ({ top, bottom, height: bottom - top }) as DOMRect
  const rects = vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    return this.matches('.list') ? place(100, 500) : this.matches('[aria-current]') ? place(1000, 1080) : place(0, 0)
  })
  render(<Viewer />)
  await screen.findByRole('link', { name: /Bo Best/ })
  expect(document.querySelector('.list')!.scrollTop).toBe(740) // its middle on the list's middle
  rects.mockRestore()
})
