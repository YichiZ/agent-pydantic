// @vitest-environment jsdom
import { SESSION_KEY } from './site.ts'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ANA, BEN, fakeFetch, fakeSupabase, job, published, session, type Reply } from './fixtures.ts'
import { App } from './queue/App.tsx'
import { SignedIn } from './SignedIn.tsx'
import { review, task, taskDetail } from './queue/fixtures.ts'
import { SITE_NAME } from './name.ts'
import { takeLink } from './link.ts'
import { Viewer } from './viewer/Viewer.tsx'

let replies: Record<string, Reply>
let calls: ReturnType<typeof fakeFetch>['calls']

beforeEach(() => {
  history.replaceState(null, '', '/queue/')
  sessionStorage.clear()
  Element.prototype.scrollTo = vi.fn() as never
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  vi.stubEnv('VITE_API_URL', 'https://api.example')
  replies = { 'GET /api/queue': { body: { me: ANA, tasks: [task()] } } }
  const fake = fakeFetch(({ method, url }) => replies[`${method} ${url.replace('https://api.example', '')}`])
  calls = fake.calls
  vi.stubGlobal('fetch', fake.fetch)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.restoreAllMocks()
})

const settle = () => act(async () => void (await new Promise((resolve) => setTimeout(resolve, 5))))
const show = async (fake: ReturnType<typeof fakeSupabase>) => {
  const view = render(<App sb={fake.sb} link={takeLink()} />)
  await settle()
  return view
}
const click = async (name: string | RegExp) => {
  fireEvent.click(screen.getByRole('button', { name }))
  await settle()
}
const type = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const heading = (name: string) => screen.queryByRole('heading', { level: 1, name })
const RECOVERY = '/queue/#access_token=abc&refresh_token=def&expires_in=3600&token_type=bearer&type=recovery'

test('says that the site is not set up without its settings', () => {
  render(<App sb={null} link={null} />)
  expect(screen.getByText(/isn't set up/)).toBeTruthy()
})

test('signs in, and tells a first-time user what to do', async () => {
  const fake = fakeSupabase(null)
  await show(fake)
  expect(screen.getByText(/administrator adds accounts/).textContent).toContain('Forgot password')
  expect(screen.queryByText(/sign up/i)).toBeNull()
  type('Email', ' ana@example.com ')
  type('Password', 'secret')
  fake.auth.signInWithPassword.mockImplementationOnce(async () => {
    fake.emit('SIGNED_IN', session())
    return { error: null }
  })
  await click('Sign in')
  expect(fake.auth.signInWithPassword).toHaveBeenCalledWith({ email: 'ana@example.com', password: 'secret' })
  expect(heading('Work queue')).toBe(document.activeElement)
  expect(screen.getByText('Ana')).toBeTruthy()
})

test.each([
  [{ code: 'invalid_credentials', status: 400, message: 'Invalid login credentials' }, /email or password is wrong/],
  [{ name: 'AuthRetryableFetchError', status: 0, message: 'Failed to fetch' }, /Can't reach the server/],
  [{ status: 429, message: 'Request rate limit reached' }, /Too many tries/],
])('a failed sign-in says why and keeps what was typed', async (error, text) => {
  const fake = fakeSupabase(null)
  fake.auth.signInWithPassword.mockResolvedValueOnce({ error })
  await show(fake)
  type('Email', 'ana@example.com')
  type('Password', 'wrong')
  await click('Sign in')
  expect(screen.getByRole('alert').textContent).toMatch(text)
  expect(screen.getByLabelText<HTMLInputElement>('Email').value).toBe('ana@example.com')
})

test('a reset email always links to the dashboard, and the answer never says whether the account exists', async () => {
  history.replaceState(null, '', '/queue/?x=1#job-a')
  const fake = fakeSupabase(null)
  await show(fake)
  await click('Forgot password')
  expect(heading('Forgot password')).toBe(document.activeElement)
  type('Email', 'ana@example.com')
  const answers = []
  for (const error of [null, { status: 429, code: 'over_email_send_rate_limit', message: 'x' }, { status: 400, code: 'email_address_invalid', message: 'x' }, { name: 'AuthRetryableFetchError', status: 504, message: 'x' }, { status: 400, code: 'email_address_not_authorized', message: 'Not authorized' }, { status: 500, message: 'Error sending' }]) {
    fake.auth.resetPasswordForEmail.mockResolvedValueOnce({ error })
    await click('Send reset email')
    expect(screen.queryByRole('alert')).toBeNull()
    answers.push(screen.getByRole('status').textContent)
  }
  expect(answers[0]).toMatch(/^If .* has an account.*If nothing comes in a few minutes, try again/)
  expect(new Set(answers).size).toBe(1)
  expect(fake.auth.resetPasswordForEmail).toHaveBeenCalledWith('ana@example.com', {
    redirectTo: `${location.origin}/dashboard/`,
  })
})

test('a reset email that could not be asked for says so', async () => {
  const [error, text] = [{ name: 'AuthRetryableFetchError', status: 0, message: 'x' }, /Can't reach/]
  const fake = fakeSupabase(null)
  fake.auth.resetPasswordForEmail.mockResolvedValueOnce({ error })
  await show(fake)
  await click('Forgot password')
  type('Email', 'ana@example.com')
  await click('Send reset email')
  expect(screen.getByRole('alert').textContent).toMatch(text)
  expect(screen.getByRole('status').textContent).toBe('')
})

test('a reset link leads to a new password, also after a reload, and then signs out the other browsers', async () => {
  history.replaceState(null, '', RECOVERY)
  const fake = fakeSupabase(null)
  const first = await show(fake)
  await click('Continue')
  expect(fake.auth.setSession).toHaveBeenCalledWith({ access_token: 'abc', refresh_token: 'def' })
  expect(location.href).not.toContain('abc')
  expect(heading('Choose a new password')).toBeTruthy()
  expect(calls).toEqual([])

  first.unmount() // a reload
  await show(fake)
  expect(heading('Choose a new password')).toBeTruthy()
  type('New password', 'too short')
  await click('Save new password')
  expect(screen.getByRole('alert').textContent).toContain('12 characters')
  expect(fake.auth.updateUser).not.toHaveBeenCalled()
  type('New password', 'long enough now')
  await click('Save new password')
  expect(fake.auth.updateUser).toHaveBeenCalledWith({ password: 'long enough now' })
  expect(fake.auth.signOut).toHaveBeenCalledWith({ scope: 'others' })
  expect(heading('Work queue')).toBeTruthy()
  expect(screen.getByText(/new password is saved/)).toBeTruthy()

  cleanup()
  await show(fake)
  expect(heading('Work queue')).toBeTruthy()
})

test('says so when the other browsers could not be signed out', async () => {
  history.replaceState(null, '', RECOVERY)
  const fake = fakeSupabase(null)
  await show(fake)
  await click('Continue')
  fake.auth.signOut.mockResolvedValueOnce({ error: { message: 'x' } })
  type('New password', 'long enough now')
  await click('Save new password')
  expect(screen.getByText(/may still be signed in/)).toBeTruthy()
})

test("someone else signing in elsewhere doesn't inherit the new-password form", async () => {
  history.replaceState(null, '', RECOVERY)
  const fake = fakeSupabase(null)
  await show(fake)
  await click('Continue')
  act(() => fake.emit('SIGNED_IN', session(BEN)))
  await settle()
  expect(heading('Choose a new password')).toBeNull()
  expect(heading('Work queue')).toBeTruthy()
})

test('an expired or used link says so and offers a new one', async () => {
  history.replaceState(null, '', '/queue/#error=access_denied&error_code=otp_expired&error_description=Buy+gold')
  await show(fakeSupabase(null))
  expect(screen.getByRole('alert').textContent).toMatch(/expired or was already used/)
  expect(screen.getByRole('button', { name: 'Send reset email' })).toBeTruthy()
  expect(document.body.textContent).not.toContain('Buy gold')
  expect(location.hash).toBe('')
})

test('an expired link also says so to someone who is signed in', async () => {
  history.replaceState(null, '', '/queue/#error=access_denied&error_code=otp_expired')
  await show(fakeSupabase(session()))
  expect(screen.getByRole('alert').textContent).toMatch(/expired or was already used/)
  await click('Continue')
  expect(heading('Work queue')).toBeTruthy()
})

test('a link opened without a network can be tried again', async () => {
  history.replaceState(null, '', RECOVERY)
  const fake = fakeSupabase(null)
  const unreachable = { name: 'AuthRetryableFetchError' }
  fake.auth.getUser.mockResolvedValueOnce({ data: { user: null }, error: unreachable })
  fake.auth.setSession.mockResolvedValueOnce({ data: { session: null }, error: unreachable })
  await show(fake)
  expect(screen.getByRole('alert').textContent).toMatch(/Can't reach/)
  await click('Try again')
  await click('Continue')
  expect(screen.getByRole('alert').textContent).toMatch(/Can't reach/)
  await click('Try again') // not asked a second time
  expect(heading('Choose a new password')).toBeTruthy()
})

test('a link pasted into an open page is taken as well', async () => {
  const fake = fakeSupabase(null)
  await show(fake)
  history.replaceState(null, '', RECOVERY)
  await act(async () => void window.dispatchEvent(new HashChangeEvent('hashchange')))
  await settle()
  await click('Continue')
  expect(heading('Choose a new password')).toBeTruthy()
  expect(location.hash).toBe('')
})

test.each([
  ['answers', async () => ({ error: null })],
  ['fails', async () => Promise.reject(new TypeError('Failed to fetch'))],
  ['hangs', () => new Promise(() => {})],
])('sign out is for this browser and ends at the form when the network %s', async (_name, signOut) => {
  const fake = fakeSupabase(session())
  fake.auth.signOut.mockImplementationOnce(signOut)
  localStorage.setItem(SESSION_KEY, '{}')
  await show(fake)
  await click('Sign out')
  // Not left to supabase-js, which first waits for a refresh under way.
  expect(localStorage.getItem(SESSION_KEY)).toBeNull()
  expect(fake.auth.admin.signOut).toHaveBeenCalledWith(session().access_token, 'local')
  expect(fake.auth.signOut).toHaveBeenCalledWith({ scope: 'local' })
  expect(heading('Sign in')).toBe(document.activeElement)
  expect(document.body.textContent).not.toContain('Chest CT')
})

test('a refused token signs out and says why', async () => {
  replies['GET /api/queue'] = { status: 401, body: { error: 'No.' } }
  const fake = fakeSupabase(session())
  await show(fake)
  expect(heading('Sign in')).toBeTruthy()
  expect(screen.getByRole('alert').textContent).toMatch(/session has ended/)
  expect(fake.auth.signOut).toHaveBeenCalledWith({ scope: 'local' })
})

test('an account that is not staff sees the message and can sign out', async () => {
  replies['GET /api/queue'] = { status: 403, body: { error: 'This account has no access to the work queue.' } }
  await show(fakeSupabase(session()))
  expect(screen.getByRole('alert').textContent).toBe('This account has no access to the work queue.')
  await click('Sign out')
  expect(heading('Sign in')).toBeTruthy()
})

test("nothing of one user is left when another tab signs in as someone else", async () => {
  history.replaceState(null, '', '/queue/#job-a')
  const held = task({ state: 'taken', review: review() })
  replies['GET /api/queue'] = { body: { me: ANA, tasks: [held] } }
  replies['GET /api/queue/job-a'] = { body: taskDetail(held) }
  const fake = fakeSupabase(session())
  await show(fake)
  type(/How was it settled/, 'called the office')
  replies['GET /api/queue'] = { body: { me: BEN, tasks: [] } }
  act(() => fake.emit('SIGNED_IN', session(BEN)))
  expect(document.body.textContent).not.toMatch(/Chest CT|Ana/)
  expect(screen.queryByRole('textbox')).toBeNull()
  expect(location.hash).toBe('')
  await settle()
  expect(screen.getByText('Ben')).toBeTruthy()
})

test("one user's action is never sent with another user's token", async () => {
  const fake = fakeSupabase(session())
  await show(fake)
  fake.auth.getSession.mockResolvedValue({ data: { session: session(BEN) }, error: null })
  await click('Take Chest CT')
  expect(calls.filter(({ method }) => method === 'POST')).toEqual([])
})

const VIEWER = { me: ANA, referrals: [job()] }
const showViewer = async (fake: ReturnType<typeof fakeSupabase>) => {
  render(
    <SignedIn sb={fake.sb} link={null}>
      <Viewer />
    </SignedIn>,
  )
  await settle()
}

test('signed out, the viewer is a form that asks for nothing, and signing in opens the referral asked for', async () => {
  history.replaceState(null, '', '/viewer/#job-a')
  replies['GET /api/referrals'] = { body: VIEWER }
  replies['GET /api/referrals/job-a'] = { body: published() }
  const fake = fakeSupabase(null)
  await showViewer(fake)
  expect(heading('Sign in')).toBeTruthy()
  expect(screen.queryByRole('navigation')).toBeNull()
  expect(calls).toEqual([])
  act(() => fake.emit('SIGNED_IN', session()))
  await settle()
  expect(screen.getByRole('heading', { name: 'Ann Able, MRI knee' })).toBeTruthy()
  expect(location.pathname + location.hash).toBe('/viewer/#job-a')
  await click('Sign out')
  expect(heading('Sign in')).toBeTruthy()
  expect(document.body.textContent).not.toContain('Ann Able')
  expect(screen.queryByRole('img')).toBeNull()
})

test('the menu leads to the three pages and says which one this is and who a manager is', async () => {
  replies['GET /api/referrals'] = { body: { ...VIEWER, me: { ...ANA, role: 'manager' } } }
  history.replaceState(null, '', '/viewer/')
  await showViewer(fakeSupabase(session()))
  const menu = within(document.querySelector<HTMLElement>('.menu')!)
  expect(menu.getAllByRole('link').map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
    ['Dashboard', '/dashboard/'],
    ['Queue', '/queue/'],
    ['Viewer', '/viewer/'],
  ])
  expect(menu.getByRole('link', { current: 'page' }).textContent).toBe('Viewer')
  expect(menu.getByText('Ana (manager)')).toBeTruthy()
})

test('going back to a page after signing out on another one shows the form', async () => {
  const fake = fakeSupabase(session())
  await show(fake)
  fake.auth.getSession.mockResolvedValue({ data: { session: null }, error: null })
  await act(async () => void window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })))
  expect(heading('Sign in')).toBeTruthy()
  expect(document.body.textContent).not.toContain('Chest CT')
})

test("signing out takes the patient's name out of the tab's title", async () => {
  history.replaceState(null, '', '/queue/#job-a')
  replies['GET /api/queue/job-a'] = { body: taskDetail() }
  await show(fakeSupabase(session()))
  expect(document.title).toContain('Chest CT')
  await click('Sign out')
  expect(document.title).toBe(`Work queue - ${SITE_NAME}`)
})

const DOWN = { data: { session: null }, error: { name: 'AuthRetryableFetchError', status: 503 } }
const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)))

test('a saved session that cannot be checked is not a sign-out, and trying again opens the page', async () => {
  const down = fakeSupabase(null) // supabase-js reports no session then
  down.auth.getSession.mockResolvedValue(DOWN)
  const reconnect = vi.fn(() => fakeSupabase(session()).sb)
  render(<App sb={down.sb} link={null} reconnect={reconnect} />)
  await settle()
  expect(screen.getByRole('alert').textContent).toMatch(/sign-in is saved.*can't be checked/)
  expect(heading('Sign in')).toBeNull()
  expect(calls).toEqual([])
  await click('Try again')
  expect(reconnect).toHaveBeenCalledOnce()
  expect(heading('Work queue')).toBeTruthy()
})

test('says that it is checking, then that nothing answers, and opens by itself if an answer comes after all', async () => {
  vi.useFakeTimers()
  try {
    const fake = fakeSupabase(null)
    let tell = (_event: string, _session: unknown) => {}
    fake.auth.onAuthStateChange.mockImplementation((listener) => {
      tell = listener as typeof tell
      return { data: { subscription: { unsubscribe: () => true } } }
    })
    render(<App sb={fake.sb} link={null} reconnect={() => fake.sb} />)
    expect(screen.getByRole('status').textContent).toBe('Checking your sign-in')
    await wait(10_000)
    expect(screen.getByRole('alert').textContent).toMatch(/can't be checked/i)
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByRole('status').textContent).toBe('Checking your sign-in')
    await wait(10_000)
    expect(screen.getByRole('alert')).toBeTruthy()
    act(() => tell('TOKEN_REFRESHED', session()))
    expect(heading('Work queue')).toBeTruthy()
  } finally {
    vi.useRealTimers()
  }
})

test('going back to a page while the sign-in server is down keeps what is on it', async () => {
  const fake = fakeSupabase(session())
  await show(fake)
  fake.auth.getSession.mockResolvedValue(DOWN)
  await act(async () => void window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })))
  expect(heading('Work queue')).toBeTruthy()
})

test('the message about a new password is not for the next person', async () => {
  history.replaceState(null, '', RECOVERY)
  const fake = fakeSupabase(null)
  await show(fake)
  await click('Continue')
  type('New password', 'long enough now')
  await click('Save new password')
  expect(screen.getByText(/new password is saved/)).toBeTruthy()
  act(() => fake.emit('SIGNED_IN', session(BEN)))
  await settle()
  expect(screen.queryByText(/new password is saved/)).toBeNull()
})

test("a link to someone else's account asks first, and Cancel keeps who is signed in", async () => {
  history.replaceState(null, '', RECOVERY)
  const fake = fakeSupabase(session())
  fake.auth.getUser.mockResolvedValue({ data: { user: session(BEN).user }, error: null })
  await show(fake)
  expect(heading('Choose a new password')).toBe(document.activeElement)
  expect(screen.getByText('This link signs you in as Ben@example.com. Continue only if that is your address.')).toBeTruthy()
  expect(fake.auth.getUser).toHaveBeenCalledWith('abc')
  await click('Cancel')
  expect(heading('Work queue')).toBeTruthy()
  expect(screen.getByText('Ana')).toBeTruthy()
  expect(fake.auth.setSession).not.toHaveBeenCalled()
})

test('a link whose token is refused counts as expired', async () => {
  history.replaceState(null, '', RECOVERY)
  const fake = fakeSupabase(null)
  fake.auth.getUser.mockResolvedValue({ data: { user: null }, error: { name: 'AuthApiError', status: 403 } })
  await show(fake)
  expect(screen.getByRole('alert').textContent).toMatch(/expired or was already used/)
  expect(fake.auth.setSession).not.toHaveBeenCalled()
})

test('a session that Supabase ends says so', async () => {
  const fake = fakeSupabase(session())
  await show(fake)
  act(() => fake.emit('SIGNED_OUT', null))
  expect(heading('Sign in')).toBeTruthy()
  expect(screen.getByRole('alert').textContent).toBe('Your session has ended. Sign in again.')
})

test('a sign-out chosen here needs no reason', async () => {
  await show(fakeSupabase(session()))
  await click('Sign out')
  expect(heading('Sign in')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

test('a note keeps its leave warning after the session has ended, until it is signed out', async () => {
  history.replaceState(null, '', '/queue/#job-a')
  const held = task({ state: 'taken', review: review() })
  replies['GET /api/queue'] = { body: { me: ANA, tasks: [held] } }
  replies['GET /api/queue/job-a'] = { body: taskDetail(held) }
  const fake = fakeSupabase(session())
  await show(fake)
  type(/How was it settled/, 'called the office')
  act(() => fake.emit('SIGNED_OUT', null))
  expect(heading('Sign in')).toBeTruthy()
  const leaving = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
  expect(leaving()).toBe(true)
  act(() => fake.emit('SIGNED_IN', session()))
  await settle()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  await click('Sign out')
  expect(leaving()).toBe(false)
})
