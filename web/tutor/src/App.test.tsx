// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

type Listener = (event: string, session: unknown) => void
const h = vi.hoisted(() => ({ listener: null as null | ((event: string, session: unknown) => void) }))
const session = { user: { id: 'u', email: 'a@b.co' } }

vi.mock('@/lib/supabase', () => ({
  supabase: {
    auth: {
      getSession: vi.fn().mockResolvedValue({ data: { session: null } }),
      onAuthStateChange: vi.fn((cb: Listener) => {
        h.listener = cb
        return { data: { subscription: { unsubscribe: vi.fn() } } }
      }),
      updateUser: vi.fn().mockResolvedValue({ data: {}, error: null }),
      signOut: vi.fn(),
    },
  },
}))
vi.mock('@/lib/chats', () => ({ listProjects: vi.fn().mockResolvedValue([]) }))

import App from './App'
import { listProjects } from '@/lib/chats'
import { supabase } from '@/lib/supabase'

afterEach(() => { cleanup(); sessionStorage.clear(); vi.mocked(listProjects).mockClear() })

describe('App password recovery', () => {
  it('shows the update-password form on PASSWORD_RECOVERY, then continues into the app', async () => {
    render(<App />)
    // supabase-js resolves getSession before it emits PASSWORD_RECOVERY; keep that order.
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeTruthy()
    await act(async () => { h.listener!('PASSWORD_RECOVERY', session) })
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'newsecret' } })
    fireEvent.submit(screen.getByLabelText('New password').closest('form')!)
    expect(await screen.findByRole('button', { name: 'Sign out' })).toBeTruthy()
    expect(supabase!.auth.updateUser).toHaveBeenCalledWith({ password: 'newsecret' })
    expect(sessionStorage.length).toBe(0)
  })

  it('a reload mid-recovery keeps the update-password form (supabase-js strips the link from the URL)', async () => {
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeTruthy()
    await act(async () => { h.listener!('PASSWORD_RECOVERY', session) })
    cleanup()  // the reload: a fresh App, getSession finds the session, no PASSWORD_RECOVERY this time
    vi.mocked(supabase!.auth.getSession).mockResolvedValueOnce({ data: { session } } as never)
    render(<App />)
    expect(await screen.findByLabelText('New password')).toBeTruthy()
  })

  it('a sign-out ends recovery: the next sign-in goes to the app', async () => {
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeTruthy()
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
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeTruthy()
    await act(async () => { h.listener!('SIGNED_IN', session) })
    expect(await screen.findByText('a@b.co')).toBeTruthy()
    expect(listProjects).toHaveBeenCalledTimes(1)
    await act(async () => { h.listener!('SIGNED_IN', { user: { id: 'u2', email: 'c@d.co' } }) })
    expect(await screen.findByText('c@d.co')).toBeTruthy()
    expect(listProjects).toHaveBeenCalledTimes(2)
  })
})
