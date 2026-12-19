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
import { supabase } from '@/lib/supabase'

afterEach(cleanup)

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
  })
})
