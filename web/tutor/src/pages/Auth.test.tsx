// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Auth } from './Auth'

afterEach(cleanup)

function fakeSb() {
  const auth = {
    signInWithPassword: vi.fn().mockResolvedValue({ data: {}, error: null }),
    signUp: vi.fn().mockResolvedValue({ data: { user: { id: 'u' }, session: null }, error: null }),
    resetPasswordForEmail: vi.fn().mockResolvedValue({ data: {}, error: null }),
  }
  return { auth, sb: { auth } as unknown as SupabaseClient }
}

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })

describe('Auth', () => {
  it('signs up with a redirect back to the app and asks to confirm when no session comes back', async () => {
    const { auth, sb } = fakeSb()
    render(<Auth sb={sb} />)
    fireEvent.click(screen.getByRole('button', { name: 'Sign up' }))
    type('Email', ' a@b.co ')
    type('Password', 'secret123')
    type('Repeat password', 'secret123')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect(await screen.findByText('Check your email to confirm your account.')).toBeTruthy()
    expect(auth.signUp).toHaveBeenCalledWith({
      email: 'a@b.co',
      password: 'secret123',
      options: { emailRedirectTo: window.location.origin },
    })
  })

  it('refuses to sign up when the passwords differ', async () => {
    const { auth, sb } = fakeSb()
    render(<Auth sb={sb} />)
    fireEvent.click(screen.getByRole('button', { name: 'Sign up' }))
    type('Email', 'a@b.co')
    type('Password', 'one')
    type('Repeat password', 'two')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect((await screen.findByRole('alert')).textContent).toBe('Passwords do not match')
    expect(auth.signUp).not.toHaveBeenCalled()
  })

  it('sends a reset link that comes back to the app', async () => {
    const { auth, sb } = fakeSb()
    render(<Auth sb={sb} />)
    fireEvent.click(screen.getByRole('button', { name: 'Forgot your password?' }))
    type('Email', 'a@b.co')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect(await screen.findByText('Check your email for a reset link.')).toBeTruthy()
    expect(auth.resetPasswordForEmail).toHaveBeenCalledWith('a@b.co', { redirectTo: window.location.origin })
  })

  it('shows a sign-in error on one line', async () => {
    const { auth, sb } = fakeSb()
    auth.signInWithPassword.mockResolvedValue({ data: {}, error: { message: 'Invalid\n  login credentials' } })
    render(<Auth sb={sb} />)
    type('Email', 'a@b.co')
    type('Password', 'x')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect((await screen.findByRole('alert')).textContent).toBe('Invalid login credentials')
  })
})
