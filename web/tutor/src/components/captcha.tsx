import { useEffect, useRef, useState, type ReactNode } from 'react'

const SCRIPT_URL = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'

type TurnstileOptions = {
  sitekey: string
  callback: (token: string) => void
  'expired-callback'?: () => void
  'error-callback'?: () => void
}
type Turnstile = {
  render: (el: HTMLElement, opts: TurnstileOptions) => string
  reset: (id: string) => void
  remove: (id: string) => void
}

declare global {
  interface Window { turnstile?: Turnstile }
}

let loading: Promise<Turnstile> | null = null

/** Adds the Turnstile script once, on first use; a failed load can be retried by the next form. */
function loadTurnstile(): Promise<Turnstile> {
  if (window.turnstile) return Promise.resolve(window.turnstile)
  loading ??= new Promise<Turnstile>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = SCRIPT_URL
    script.async = true
    script.onload = () => (window.turnstile ? resolve(window.turnstile) : reject(new Error('no turnstile')))
    script.onerror = () => reject(new Error('script failed to load'))
    document.head.appendChild(script)
  }).catch((e: Error) => { loading = null; throw e })
  return loading!
}

export type Captcha = {
  /** The widget to place in the form; null when CAPTCHA is off. */
  widget: ReactNode
  /** False while a CAPTCHA is required and not yet solved. */
  ready: boolean
  /** Spread into the Supabase auth call's options: `{ captchaToken }`, or nothing when CAPTCHA is off. */
  option: { captchaToken?: string }
  /** Call after a failed attempt: Turnstile tokens are single-use. */
  reset: () => void
}

/**
 * Cloudflare Turnstile for the auth forms, on only when VITE_TURNSTILE_SITE_KEY is set (Supabase CAPTCHA protection
 * then covers sign-up, sign-in and password recovery). Off, the forms behave exactly as without it.
 */
export function useCaptcha(): Captcha {
  const siteKey = import.meta.env.VITE_TURNSTILE_SITE_KEY as string | undefined
  const box = useRef<HTMLDivElement>(null)
  const widgetId = useRef<string | null>(null)
  const [token, setToken] = useState('')
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!siteKey) return
    let gone = false
    loadTurnstile()
      .then((t) => {
        if (gone || !box.current) return
        widgetId.current = t.render(box.current, {
          sitekey: siteKey,
          callback: setToken,
          'expired-callback': () => setToken(''),
          'error-callback': () => setToken(''),
        })
      })
      .catch((e: Error) => {
        console.warn(`Turnstile: ${e.message}`)
        if (!gone) setFailed(true)
      })
    return () => {
      gone = true
      if (widgetId.current) window.turnstile?.remove(widgetId.current)
      widgetId.current = null
    }
  }, [siteKey])

  if (!siteKey) return { widget: null, ready: true, option: {}, reset: () => {} }
  return {
    widget: (
      <div className="flex flex-col gap-2">
        <div ref={box} />
        {failed && (
          <p role="alert" className="text-sm text-destructive">
            The security check didn’t load. Check your connection and reload the page.
          </p>
        )}
      </div>
    ),
    ready: token !== '',
    option: token ? { captchaToken: token } : {},
    reset: () => {
      setToken('')
      if (widgetId.current) window.turnstile?.reset(widgetId.current)
    },
  }
}
