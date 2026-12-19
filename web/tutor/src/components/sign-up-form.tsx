import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { oneLine } from '@/lib/chats'
import { LinkButton } from '@/components/link-button'

export function SignUpForm({ sb, onSignIn }: { sb: SupabaseClient; onSignIn: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [repeatPassword, setRepeatPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    if (password !== repeatPassword) {
      setError('Passwords do not match')
      return
    }
    setBusy(true)
    const { data, error } = await sb.auth.signUp({
      email: email.trim(),
      password,
      options: { emailRedirectTo: window.location.origin },
    })
    setBusy(false)
    if (error) setError(oneLine(error.message))
    // With email confirmation off a session comes back and App switches to the app on its own.
    else if (!data.session) setSent(true)
  }

  return (
    <form onSubmit={submit} className="flex w-full max-w-sm flex-col gap-4">
      <h1 className="text-xl font-semibold">Sign up for Tutor</h1>
      {sent ? (
        <p role="status" className="text-sm">Check your email to confirm your account.</p>
      ) : (
        <>
          <div className="flex flex-col gap-2">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" autoComplete="email" required value={email}
              onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="password">Password</Label>
            <Input id="password" type="password" autoComplete="new-password" required value={password}
              onChange={(e) => setPassword(e.target.value)} />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="repeat-password">Repeat password</Label>
            <Input id="repeat-password" type="password" autoComplete="new-password" required value={repeatPassword}
              onChange={(e) => setRepeatPassword(e.target.value)} />
          </div>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <Button type="submit" disabled={busy}>{busy ? 'Creating an account…' : 'Sign up'}</Button>
        </>
      )}
      <p className="text-center text-sm">
        Already have an account? <LinkButton onClick={onSignIn}>Sign in</LinkButton>
      </p>
    </form>
  )
}
