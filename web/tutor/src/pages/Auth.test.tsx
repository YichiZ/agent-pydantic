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
    resetPasswordForEmail: vi.fn().mockResolvedValue({ data: {}, error: null }),
  }
  const rpc = vi.fn().mockResolvedValue({ data: null, error: null })
  const schema = vi.fn(() => ({ rpc }))
  return { auth, rpc, sb: { auth, schema } as unknown as SupabaseClient }
}

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })

describe('Auth', () => {
  it('puts the email on the waitlist, asks for no password, and says so', async () => {
    const { rpc, sb } = fakeSb()
    window.history.pushState(null, '', '/signup')
    render(<Auth sb={sb} />)
    expect(screen.queryByLabelText(/password/i)).toBeNull()
    type('Email', ' a@b.co ')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect((await screen.findByRole('status')).textContent).toContain('You’re on the list')
    expect(rpc).toHaveBeenCalledWith('join_waitlist', { address: 'a@b.co' })
  })

  it('shows why the waitlist refused, and lets them try again', async () => {
    const { rpc, sb } = fakeSb()
    rpc.mockResolvedValueOnce({ data: null, error: { message: 'Enter a valid email address.' } })
    window.history.pushState(null, '', '/signup')
    render(<Auth sb={sb} />)
    type('Email', 'a@b')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect((await screen.findByRole('alert')).textContent).toBe('Enter a valid email address.')
    expect((screen.getByRole('button', { name: 'Join the waitlist' }) as HTMLButtonElement).disabled).toBe(false)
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

  it('links between the pages by path: Log in -> Join the waitlist -> Log in', () => {
    const { sb } = fakeSb()
    window.history.pushState(null, '', '/login')
    render(<Auth sb={sb} />)
    expect(screen.getByRole('heading', { name: 'Log in to Tutor' })).toBeTruthy()
    fireEvent.click(screen.getByRole('link', { name: 'Join the waitlist' }))
    expect(window.location.pathname).toBe('/signup')
    expect(screen.getByRole('heading', { name: 'Join the waitlist' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Join the waitlist' })).toBeTruthy()
    fireEvent.click(screen.getByRole('link', { name: 'Log in' }))
    expect(window.location.pathname).toBe('/login')
    expect(screen.getByRole('button', { name: 'Log in' })).toBeTruthy()
  })
})

describe('Auth without a Turnstile site key', () => {
  it('loads no CAPTCHA and leaves the forms as they were', () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', '')
    const { sb } = fakeSb()
    window.history.pushState(null, '', '/login')
    render(<Auth sb={sb} />)
    expect(document.querySelector('script[src*="turnstile"]')).toBeNull()
    expect((screen.getByRole('button', { name: 'Log in' }) as HTMLButtonElement).disabled).toBe(false)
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
    window.history.pushState(null, '', '/login')
    render(<Auth sb={sb} />)
    const script = document.querySelector<HTMLScriptElement>('script[src*="challenges.cloudflare.com/turnstile"]')
    expect(script?.src).toBe('https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit')
  })

  it('logs in with the token, keeps submit disabled until solved, and resets the widget after a failure', async () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', 'site-key')
    const { turnstile, solve, widget } = fakeTurnstile()
    const { auth, sb } = fakeSb()
    auth.signInWithPassword.mockResolvedValueOnce({ data: {}, error: { message: 'captcha failed' } })
    window.history.pushState(null, '', '/login')
    render(<Auth sb={sb} />)
    await vi.waitFor(() => expect(widget.opts?.sitekey).toBe('site-key'))
    expect(submitButton('Log in').disabled).toBe(true)
    await solve('tok-1')
    expect(submitButton('Log in').disabled).toBe(false)
    type('Email', 'a@b.co')
    type('Password', 'secret123')
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!)
    expect((await screen.findByRole('alert')).textContent).toBe('captcha failed')
    expect(auth.signInWithPassword).toHaveBeenCalledWith({
      email: 'a@b.co',
      password: 'secret123',
      options: { captchaToken: 'tok-1' },
    })
    expect(turnstile.reset).toHaveBeenCalledWith('w1')
    expect(submitButton('Log in').disabled).toBe(true)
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
