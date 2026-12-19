// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Auth } from './Auth'

window.scrollTo = () => {}  // jsdom doesn't implement it; navigate() calls it
afterEach(() => {
  cleanup()
  window.history.pushState(null, '', '/')
  vi.unstubAllEnvs()
  delete window.turnstile
  document.querySelectorAll('script').forEach((s) => s.remove())
})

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
    window.history.pushState(null, '', '/signup')
    render(<Auth sb={sb} />)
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
    window.history.pushState(null, '', '/signup')
    render(<Auth sb={sb} />)
    type('Email', 'a@b.co')
    type('Password', 'one')
    type('Repeat password', 'two')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect((await screen.findByRole('alert')).textContent).toBe('Passwords do not match')
    expect(auth.signUp).not.toHaveBeenCalled()
  })

  it('sends a reset link that comes back to the app', async () => {
    const { auth, sb } = fakeSb()
    window.history.pushState(null, '', '/login')
    render(<Auth sb={sb} />)
    fireEvent.click(screen.getByRole('link', { name: 'Forgot your password?' }))
    expect(window.location.pathname).toBe('/forgot-password')
    expect(screen.getByRole('heading', { name: 'Reset your password' })).toBeTruthy()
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

  it('links between the pages by path: Log in -> Sign up -> Log in', () => {
    const { sb } = fakeSb()
    window.history.pushState(null, '', '/login')
    render(<Auth sb={sb} />)
    expect(screen.getByRole('heading', { name: 'Log in to Tutor' })).toBeTruthy()
    fireEvent.click(screen.getByRole('link', { name: 'Sign up' }))
    expect(window.location.pathname).toBe('/signup')
    expect(screen.getByRole('heading', { name: 'Create your account' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Create account' })).toBeTruthy()
    fireEvent.click(screen.getByRole('link', { name: 'Log in' }))
    expect(window.location.pathname).toBe('/login')
    expect(screen.getByRole('button', { name: 'Log in' })).toBeTruthy()
  })
})

describe('Auth without a Turnstile site key', () => {
  it('loads no CAPTCHA and leaves the forms as they were', () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', '')
    const { sb } = fakeSb()
    window.history.pushState(null, '', '/signup')
    render(<Auth sb={sb} />)
    expect(document.querySelector('script[src*="turnstile"]')).toBeNull()
    expect((screen.getByRole('button', { name: 'Create account' }) as HTMLButtonElement).disabled).toBe(false)
  })
})

describe('Auth with a Turnstile site key', () => {
  type Opts = { sitekey: string; callback: (token: string) => void }
  function fakeTurnstile() {
    const widget = { opts: null as Opts | null }
    window.turnstile = {
      render: vi.fn((_el: HTMLElement, opts: Opts) => { widget.opts = opts; return 'w1' }),
      reset: vi.fn(),
      remove: vi.fn(),
    }
    return { turnstile: window.turnstile, solve: async (token: string) => act(() => widget.opts!.callback(token)), widget }
  }
  const submitButton = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement

  it('loads the Turnstile script lazily with explicit render when the API is missing', () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', 'site-key')
    const { sb } = fakeSb()
    window.history.pushState(null, '', '/signup')
    render(<Auth sb={sb} />)
    const script = document.querySelector<HTMLScriptElement>('script[src*="challenges.cloudflare.com/turnstile"]')
    expect(script?.src).toBe('https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit')
  })

  it('signs up with the token, keeps submit disabled until solved, and resets the widget after a failure', async () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', 'site-key')
    const { turnstile, solve, widget } = fakeTurnstile()
    const { auth, sb } = fakeSb()
    auth.signUp.mockResolvedValueOnce({ data: { user: null, session: null }, error: { message: 'captcha failed' } })
    window.history.pushState(null, '', '/signup')
    render(<Auth sb={sb} />)
    await vi.waitFor(() => expect(widget.opts?.sitekey).toBe('site-key'))
    expect(submitButton('Create account').disabled).toBe(true)
    await solve('tok-1')
    expect(submitButton('Create account').disabled).toBe(false)
    type('Email', 'a@b.co')
    type('Password', 'secret123')
    type('Repeat password', 'secret123')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect((await screen.findByRole('alert')).textContent).toBe('captcha failed')
    expect(auth.signUp).toHaveBeenCalledWith({
      email: 'a@b.co',
      password: 'secret123',
      options: { emailRedirectTo: window.location.origin, captchaToken: 'tok-1' },
    })
    expect(turnstile.reset).toHaveBeenCalledWith('w1')
    expect(submitButton('Create account').disabled).toBe(true)
  })

  it('passes the token on log in', async () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', 'site-key')
    const { solve, widget } = fakeTurnstile()
    const { auth, sb } = fakeSb()
    window.history.pushState(null, '', '/login')
    render(<Auth sb={sb} />)
    await vi.waitFor(() => expect(widget.opts).not.toBeNull())
    expect(submitButton('Log in').disabled).toBe(true)
    await solve('tok-2')
    type('Email', 'a@b.co')
    type('Password', 'x')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    await vi.waitFor(() => expect(auth.signInWithPassword).toHaveBeenCalledWith({
      email: 'a@b.co', password: 'x', options: { captchaToken: 'tok-2' },
    }))
  })

  it('passes the token on password reset', async () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', 'site-key')
    const { solve, widget } = fakeTurnstile()
    const { auth, sb } = fakeSb()
    window.history.pushState(null, '', '/forgot-password')
    render(<Auth sb={sb} />)
    await vi.waitFor(() => expect(widget.opts).not.toBeNull())
    await solve('tok-3')
    type('Email', 'a@b.co')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect(await screen.findByText('Check your email for a reset link.')).toBeTruthy()
    expect(auth.resetPasswordForEmail).toHaveBeenCalledWith('a@b.co', {
      redirectTo: window.location.origin, captchaToken: 'tok-3',
    })
  })
})
