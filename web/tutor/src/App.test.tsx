// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

type Listener = (event: string, session: unknown) => void
const h = vi.hoisted(() => ({ listener: null as null | ((event: string, session: unknown) => void), invited: false }))
const session = { user: { id: 'u', email: 'a@b.co' } }

vi.mock('@/lib/supabase', () => ({
  get invited() { return h.invited },
  supabase: {
    auth: {
      getSession: vi.fn().mockResolvedValue({ data: { session: null } }),
      onAuthStateChange: vi.fn((cb: Listener) => {
        h.listener = cb
        return { data: { subscription: { unsubscribe: vi.fn() } } }
      }),
      updateUser: vi.fn().mockResolvedValue({ data: {}, error: null }),
      signOut: vi.fn().mockResolvedValue({ error: null }),
    },
  },
}))
vi.mock('@/lib/chats', async (load) => ({
  ...await load<typeof import('@/lib/chats')>(),
  ensureStarterProjects: vi.fn().mockResolvedValue(undefined),
  listProjects: vi.fn().mockResolvedValue([]),
}))
vi.mock('@/pages/Landing', () => ({ Landing: () => <h1>Landing</h1> }))

import App from './App'
import { listProjects } from '@/lib/chats'
import { supabase } from '@/lib/supabase'

const go = (path: string) => window.history.pushState(null, '', path)

beforeEach(() => go('/login'))
window.scrollTo = () => {}  // jsdom doesn't implement it; navigate() calls it
afterEach(() => { cleanup(); h.invited = false; sessionStorage.clear(); vi.mocked(listProjects).mockClear(); go('/') })

describe('App password recovery', () => {
  it('shows the update-password form on PASSWORD_RECOVERY, then continues into the app', async () => {
    render(<App />)
    // supabase-js resolves getSession before it emits PASSWORD_RECOVERY; keep that order.
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeTruthy()
    await act(async () => { h.listener!('PASSWORD_RECOVERY', session) })
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'newsecret' } })
    fireEvent.submit(screen.getByLabelText('New password').closest('form')!)
    expect(await screen.findByRole('button', { name: 'Sign out' })).toBeTruthy()
    expect(window.location.pathname).toBe('/app')
    expect(supabase!.auth.updateUser).toHaveBeenCalledWith({ password: 'newsecret' })
    expect(sessionStorage.length).toBe(0)
  })

  it('a reload mid-recovery keeps the update-password form (supabase-js strips the link from the URL)', async () => {
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeTruthy()
    await act(async () => { h.listener!('PASSWORD_RECOVERY', session) })
    cleanup()  // the reload: a fresh App, getSession finds the session, no PASSWORD_RECOVERY this time
    vi.mocked(supabase!.auth.getSession).mockResolvedValueOnce({ data: { session } } as never)
    render(<App />)
    expect(await screen.findByLabelText('New password')).toBeTruthy()
  })

  it('an invite link asks for a password first, also after a reload, then opens the app', async () => {
    h.invited = true
    vi.mocked(supabase!.auth.getSession).mockResolvedValueOnce({ data: { session } } as never)
    render(<App />)
    expect(await screen.findByLabelText('New password')).toBeTruthy()
    cleanup()
    h.invited = false  // the reload: supabase-js has stripped the hash
    vi.mocked(supabase!.auth.getSession).mockResolvedValueOnce({ data: { session } } as never)
    render(<App />)
    fireEvent.change(await screen.findByLabelText('New password'), { target: { value: 'mypassword' } })
    fireEvent.submit(screen.getByLabelText('New password').closest('form')!)
    expect(await screen.findByRole('button', { name: 'Sign out' })).toBeTruthy()
    expect(sessionStorage.length).toBe(0)
  })

  it('a sign-out ends recovery: the next sign-in goes to the app', async () => {
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeTruthy()
    await act(async () => { h.listener!('PASSWORD_RECOVERY', session) })
    await act(async () => { h.listener!('SIGNED_OUT', null) })
    await act(async () => { h.listener!('SIGNED_IN', session) })
    expect(await screen.findByRole('button', { name: 'Sign out' })).toBeTruthy()
    expect(screen.queryByLabelText('New password')).toBeNull()
  })
})

describe('App account switch', () => {
  it("another account signing in (e.g. from a second tab) starts a fresh Home, not the old user's state", async () => {
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeTruthy()
    await act(async () => { h.listener!('SIGNED_IN', session) })
    expect(await screen.findByText('a@b.co')).toBeTruthy()
    expect(listProjects).toHaveBeenCalledTimes(1)
    await act(async () => { h.listener!('SIGNED_IN', { user: { id: 'u2', email: 'c@d.co' } }) })
    expect(await screen.findByText('c@d.co')).toBeTruthy()
    expect(listProjects).toHaveBeenCalledTimes(2)
  })
})

describe('App routes', () => {
  const signedIn = () => vi.mocked(supabase!.auth.getSession).mockResolvedValueOnce({ data: { session } } as never)

  it('sends a signed-out visitor on /app to /login', async () => {
    go('/app')
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeTruthy()
    expect(window.location.pathname).toBe('/login')
  })

  it('sends a signed-in user on /login to /app', async () => {
    signedIn()
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Sign out' })).toBeTruthy()
    expect(window.location.pathname).toBe('/app')
  })

  it('sends an unknown path home', async () => {
    go('/nope')
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Landing' })).toBeTruthy()
    expect(window.location.pathname).toBe('/')
  })

  it('shows the waitlist form on /signup', async () => {
    go('/signup')
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Join the waitlist' })).toBeTruthy()
  })

  it('signing out lands on the home page', async () => {
    signedIn()
    vi.mocked(supabase!.auth.signOut).mockImplementationOnce(async () => {
      h.listener!('SIGNED_OUT', null)
      return { error: null }
    })
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('heading', { name: 'Landing' })).toBeTruthy()
    expect(window.location.pathname).toBe('/')
  })

  it('a failed sign-out shows the error and stays on /app', async () => {
    signedIn()
    vi.mocked(supabase!.auth.signOut).mockResolvedValueOnce({ error: { message: 'Network down' } } as never)
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Network down')
    expect(window.location.pathname).toBe('/app')
  })

  it('shows an empty state when the user has no projects', async () => {
    signedIn()
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'No projects yet' })).toBeTruthy()
  })
})
