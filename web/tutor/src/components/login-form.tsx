import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { oneLine } from '@/lib/chats'
import { LinkButton } from '@/components/link-button'

export function LoginForm({ sb, onSignUp, onForgot }: { sb: SupabaseClient; onSignUp: () => void; onForgot: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    // On success App's onAuthStateChange swaps this page for the app.
    const { error } = await sb.auth.signInWithPassword({ email: email.trim(), password })
    if (error) setError(oneLine(error.message))
    setBusy(false)
  }

  return (
    <form onSubmit={submit} className="flex w-full max-w-sm flex-col gap-4">
      <h1 className="text-xl font-semibold">Sign in to Tutor</h1>
      <div className="flex flex-col gap-2">
        <Label htmlFor="email">Email</Label>
        <Input id="email" type="email" autoComplete="email" required value={email}
          onChange={(e) => setEmail(e.target.value)} />
      </div>
      <div className="flex flex-col gap-2">
        <div className="flex items-center">
          <Label htmlFor="password">Password</Label>
          <LinkButton className="ml-auto" onClick={onForgot}>Forgot your password?</LinkButton>
        </div>
        <Input id="password" type="password" autoComplete="current-password" required value={password}
          onChange={(e) => setPassword(e.target.value)} />
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <Button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
      <p className="text-center text-sm">
        Don&apos;t have an account? <LinkButton onClick={onSignUp}>Sign up</LinkButton>
      </p>
    </form>
  )
}
