import { useEffect, useRef, useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { NO_API } from './api.ts'
import { SITE_NAME } from './name.ts'
import { isUnreachable } from './staffApi.ts'

const MIN_PASSWORD = 12
const LINK_BROKEN = 'This link has expired or was already used.'
// The same for every answer, because even "too many tries" is only said about an address that has an account.
const RESET_ANSWER =
  'If that address has an account, an email with a link is on its way. If nothing comes in a few minutes, try again. Use the newest email, because older links stop working.'

type AuthFailure = { message?: string; status?: number; code?: string }

function explain(error: AuthFailure): string {
  if (isUnreachable(error)) return NO_API
  if (error.status === 429) return 'Too many tries. Wait a few minutes, then try again.'
  if (error.code === 'invalid_credentials') return 'The email or password is wrong.'
  return error.message || "That didn't work. Try again."
}

/** Runs one request to Supabase at a time and keeps what went wrong. */
function useRequest() {
  const busy = useRef(false)
  const [state, setState] = useState<{ sending: boolean; error: string }>({ sending: false, error: '' })
  const run = async (request: () => Promise<{ error: AuthFailure | null }>): Promise<AuthFailure | null> => {
    if (busy.current) return { message: '' }
    busy.current = true
    setState({ sending: true, error: '' })
    const { error } = await request().catch((thrown: AuthFailure) => ({ error: thrown }))
    busy.current = false
    setState({ sending: false, error: error ? explain(error) : '' })
    return error
  }
  return { ...state, run, fail: (error: string) => setState({ sending: false, error }) }
}

/** One of the pages around the app. Its heading takes the focus, so that a screen reader says where the user is. */
export function Card({ title, children }: { title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  return (
    <main className="card">
      <h1 ref={heading} tabIndex={-1}>
        {title}
      </h1>
      {children}
    </main>
  )
}

export const Alert = ({ children }: { children: ReactNode }) =>
  children ? (
    <p className="alert" role="alert">
      {children}
    </p>
  ) : null

function Field({ label, id, ...input }: { label: string; id: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} required {...input} />
    </div>
  )
}

type SignedOutProps = {
  sb: SupabaseClient
  /** Why the user is here, if not by choice. */
  why: string
  /** The user came with a link that no longer works, so what they need is a new one. */
  brokenLink: boolean
  onLinkSeen: () => void
}

export function SignedOut({ sb, why, brokenLink, onLinkSeen }: SignedOutProps) {
  const [forgot, setForgot] = useState(false)
  const [email, setEmail] = useState('')
  const field = (
    <Field
      label="Email"
      id="email"
      type="email"
      autoComplete="username"
      value={email}
      onChange={(event) => setEmail(event.target.value)}
    />
  )
  const back = () => {
    setForgot(false)
    onLinkSeen()
  }
  return forgot || brokenLink ? (
    <ForgotPassword key="forgot" sb={sb} email={email.trim()} field={field} linkFailed={brokenLink} onBack={back} />
  ) : (
    <SignIn key="sign-in" sb={sb} email={email.trim()} field={field} why={why} onForgot={() => setForgot(true)} />
  )
}

type FormProps = { sb: SupabaseClient; email: string; field: ReactNode }

function SignIn({ sb, email, field, why, onForgot }: FormProps & { why: string; onForgot: () => void }) {
  const [password, setPassword] = useState('')
  const { sending, error, run } = useRequest()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void run(() => sb.auth.signInWithPassword({ email, password })) // SignedIn hears about the new session
  }
  return (
    <Card title="Sign in">
      <p>
        For clinic staff who use <b>{SITE_NAME}</b>.
      </p>
      <Alert>{error || why}</Alert>
      <form onSubmit={submit}>
        {field}
        <Field
          label="Password"
          id="password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <button type="submit" className="primary" aria-disabled={sending}>
          {sending ? 'Signing in' : 'Sign in'}
        </button>
        <button type="button" className="plain" onClick={onForgot}>
          Forgot password
        </button>
      </form>
      <p className="meta">
        An administrator adds accounts. First time here? Choose "Forgot password" to set your password.
      </p>
    </Card>
  )
}

const isUnanswered = (error: AuthFailure) => isUnreachable(error) && !error.status

type ForgotProps = FormProps & { linkFailed: boolean; onBack: () => void }

function ForgotPassword({ sb, email, field, linkFailed, onBack }: ForgotProps) {
  const [sent, setSent] = useState(false)
  const { sending, error, run } = useRequest()
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (sending) return
    setSent(false)
    const failure = await run(async () => {
      // Always the same page, because Supabase only sends people to addresses on its list.
      const redirectTo = `${location.origin}/dashboard/`
      const { error: refused } = await sb.auth.resetPasswordForEmail(email, { redirectTo })
      return { error: refused && isUnanswered(refused) ? refused : null }
    })
    setSent(!failure)
  }
  return (
    <Card title="Forgot password">
      <p>We'll email you a link to choose a new password. This is also how you set your first one.</p>
      <Alert>{error || (linkFailed && !sent && `${LINK_BROKEN} Ask for a new one here.`)}</Alert>
      <form onSubmit={submit}>
        {field}
        <button type="submit" className="primary" aria-disabled={sending}>
          {sending ? 'Sending' : 'Send reset email'}
        </button>
        <button type="button" className="plain" onClick={onBack}>
          Back to sign in
        </button>
      </form>
      <p className="note" role="status">
        {sent && RESET_ANSWER}
      </p>
    </Card>
  )
}

type NewPasswordProps = {
  sb: SupabaseClient
  email: string
  onDone: (message: string) => void
  onSignOut: () => void
}

export function NewPassword({ sb, email, onDone, onSignOut }: NewPasswordProps) {
  const [password, setPassword] = useState('')
  const { sending, error, run, fail } = useRequest()
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (sending) return
    if (password.length < MIN_PASSWORD) return fail(`Use at least ${MIN_PASSWORD} characters.`)
    let othersSignedOut = false
    const failure = await run(async () => {
      const { error: refused } = await sb.auth.updateUser({ password })
      if (refused) return { error: refused }
      const others = await sb.auth.signOut({ scope: 'others' }).catch((thrown: unknown) => ({ error: thrown }))
      othersSignedOut = !others.error
      return { error: null }
    })
    if (failure) return
    onDone(
      othersSignedOut
        ? 'Your new password is saved. Other browsers were signed out.'
        : "Your new password is saved, but other browsers may still be signed in. We couldn't sign them out.",
    )
  }
  return (
    <Card title="Choose a new password">
      <p>
        For {email}. Use at least {MIN_PASSWORD} characters.
      </p>
      <Alert>{error}</Alert>
      <form onSubmit={submit}>
        {/* Tells a password manager which account this is for. */}
        <input type="email" autoComplete="username" value={email} readOnly hidden />
        <Field
          label="New password"
          id="new-password"
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <button type="submit" className="primary" aria-disabled={sending}>
          {sending ? 'Saving' : 'Save new password'}
        </button>
        <button type="button" className="plain" onClick={onSignOut}>
          Sign out
        </button>
      </form>
    </Card>
  )
}

/** The link is being checked, or couldn't be. */
type CheckingProps = { what: 'link' | 'sign-in'; problem: string | false; onRetry: () => void }

export function Checking({ what, problem, onRetry }: CheckingProps) {
  return (
    <Card title={SITE_NAME}>
      <p role="status">{!problem && `Checking your ${what}`}</p>
      {problem && (
        <>
          <Alert>{problem}</Alert>
          <button type="button" className="primary" onClick={onRetry}>
            Try again
          </button>
        </>
      )}
    </Card>
  )
}

type LinkQuestionProps = { email: string; onContinue: () => void; onCancel: () => void }

/** Anyone can make a link to their own account, and what is done after it would then be done there. */
export function LinkQuestion({ email, onContinue, onCancel }: LinkQuestionProps) {
  return (
    <Card title="Choose a new password">
      <p>This link signs you in as {email}. Continue only if that is your address.</p>
      <button type="button" className="primary" onClick={onContinue}>
        Continue
      </button>
      <button type="button" className="plain" onClick={onCancel}>
        Cancel
      </button>
    </Card>
  )
}

/** For someone who is signed in already. */
export function LinkBroken({ onContinue }: { onContinue: () => void }) {
  return (
    <Card title={SITE_NAME}>
      <Alert>{LINK_BROKEN} You are still signed in. To change your password, sign out and choose "Forgot password".</Alert>
      <button type="button" className="primary" onClick={onContinue}>
        Continue
      </button>
    </Card>
  )
}
