import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { AuthHeader, authLinkClass } from '@/components/auth-shell'
import { useCaptcha } from '@/components/captcha'
import { oneLine } from '@/lib/chats'
import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'

export function SignUpForm({ sb }: { sb: SupabaseClient }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [repeatPassword, setRepeatPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)
  const captcha = useCaptcha()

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
      options: { emailRedirectTo: window.location.origin, ...captcha.option },
    })
    setBusy(false)
    if (error) {
      setError(oneLine(error.message))
      captcha.reset()
    }
    // With email confirmation off a session comes back and App switches to the app on its own.
    else if (!data.session) setSent(true)
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <AuthHeader title="Create your account" subtitle="Takes a minute: just an email and a password." />
      {sent ? (
        <p role="status" className="rounded-lg border bg-white p-4 text-sm">Check your email to confirm your account.</p>
      ) : (
        <>
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" autoComplete="email" required value={email} className="h-11 bg-white"
                onChange={(e) => setEmail(e.target.value)} />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="password">Password</Label>
              <Input id="password" type="password" autoComplete="new-password" required value={password}
                className="h-11 bg-white" onChange={(e) => setPassword(e.target.value)} />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="repeat-password">Repeat password</Label>
              <Input id="repeat-password" type="password" autoComplete="new-password" required value={repeatPassword}
                className="h-11 bg-white" onChange={(e) => setRepeatPassword(e.target.value)} />
            </div>
          </div>
          {captcha.widget}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <Button type="submit" disabled={busy || !captcha.ready} className="h-11 w-full">
            {busy ? 'Creating account…' : 'Create account'}
          </Button>
        </>
      )}
      <p className="text-center text-sm text-graphite">
        Already have an account? <Link to={PATHS.login} className={authLinkClass}>Log in</Link>
      </p>
    </form>
  )
}
