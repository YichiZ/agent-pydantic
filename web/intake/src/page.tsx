import { StrictMode, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { createClient } from '@supabase/supabase-js'
import { authFetch } from './authFetch.ts'
import { takeLink } from './link.ts'
import { apiUrl, SESSION_KEY } from './site.ts'
import './index.css'

/** The reset link this page was opened with. Taken first of all, so that no token stays in the address. */
export const link = takeLink()

const url: string | undefined = import.meta.env.VITE_SUPABASE_URL
const key: string | undefined = import.meta.env.VITE_SUPABASE_ANON_KEY
// takeLink reads the link, so supabase-js must not.
const auth = { detectSessionInUrl: false, storageKey: SESSION_KEY }
const connect = () => (url && key && apiUrl() ? createClient(url, key, { auth, global: { fetch: authFetch } }) : null)
export let sb = connect()

/** A client that has forgotten the last failure: the old one repeats it for a minute without asking the server. */
export function reconnect() {
  void sb?.auth.dispose()
  sb = connect()
  return sb
}

export const show = (page: ReactNode) => createRoot(document.getElementById('root')!).render(<StrictMode>{page}</StrictMode>)
