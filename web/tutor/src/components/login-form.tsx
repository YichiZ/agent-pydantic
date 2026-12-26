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
import { cn } from '@/lib/utils'

export function LoginForm({ sb }: { sb: SupabaseClient }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const captcha = useCaptcha()

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    // On success App's onAuthStateChange sends the user to the app.
    const { error } = await sb.auth.signInWithPassword({
      email: email.trim(),
      password,
      ...(captcha.option.captchaToken && { options: captcha.option }),
    })
    if (error) {
      setError(oneLine(error.message))
      captcha.reset()
    }
    setBusy(false)
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <AuthHeader title="Log in to Tutor" subtitle="Pick up where you left off." />
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" autoComplete="email" required value={email} className="h-11 bg-white"
            onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="flex flex-col gap-2">
          <div className="flex items-center">
            <Label htmlFor="password">Password</Label>
            <Link to={PATHS.forgot} className={cn(authLinkClass, 'ml-auto text-sm')}>Forgot your password?</Link>
          </div>
          <Input id="password" type="password" autoComplete="current-password" required value={password}
            className="h-11 bg-white" onChange={(e) => setPassword(e.target.value)} />
        </div>
      </div>
      {captcha.widget}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <Button type="submit" disabled={busy || !captcha.ready} className="h-11 w-full">{busy ? 'Logging in…' : 'Log in'}</Button>
      <p className="text-center text-sm text-graphite">
        Don&apos;t have an account? <Link to={PATHS.signup} className={authLinkClass}>Join the waitlist</Link>
      </p>
    </form>
  )
}
