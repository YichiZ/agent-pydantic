import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { callApi, NO_API, RequestError } from './api.ts'
import { apiUrl } from './site.ts'

const NO_ACCESS = 'This account has no access to this site.'
const ENDED = 'Your session has ended. Sign in again.'

/** What supabase-js reports when nothing answered, or a gateway did. */
export const isUnreachable = (error: unknown): boolean =>
  error instanceof TypeError || (error as { name?: string } | null)?.name === 'AuthRetryableFetchError'

export type Handlers = {
  /** The session is over. The token is the refused one, or null if there was none. */
  onEnded: (token: string | null) => void
  onDenied: (token: string, message: string) => void
  /** Another tab has signed in as someone else. */
  onSession: (session: Session) => void
}

type PostOptions = {
  signal?: AbortSignal
  /** Needs a role as well. A 403 can then be about that, so it doesn't close the page. */
  byRole?: boolean
}

export type StaffApi = ReturnType<typeof staffApi>

/** The requests of one user. None is ever sent with another user's token. */
export function staffApi(sb: SupabaseClient, userId: string, { onEnded, onDenied, onSession }: Handlers) {
  const tokenOf = async (): Promise<string> => {
    const { data, error } = await sb.auth.getSession()
    if (data.session?.user.id === userId) return data.session.access_token
    if (!data.session && isUnreachable(error)) throw new RequestError(NO_API)
    if (data.session) onSession(data.session)
    else onEnded(null)
    throw new RequestError(ENDED)
  }

  const send = async <T>(call: (init: RequestInit) => Promise<T>, init: RequestInit, byRole = false): Promise<T> => {
    const token = await tokenOf()
    try {
      return await call({ ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } })
    } catch (error) {
      if (error instanceof RequestError && !init.signal?.aborted) {
        if (error.status === 401) onEnded(token)
        if (error.status === 403 && !byRole) onDenied(token, error.message)
      }
      throw error
    }
  }

  const fetchImage = async (path: string, init: RequestInit): Promise<Blob> => {
    const response = await fetch(`${apiUrl()}${path}`, init).catch(() => {
      throw new RequestError(NO_API)
    })
    if (!response.ok) throw new RequestError(NO_ACCESS, response.status) // only a 403's text is ever shown
    return response.blob()
  }

  return {
    load: <T>(path: string, init: RequestInit) => send((signed) => callApi<T>(path, signed), init),
    loadImage: (path: string, signal: AbortSignal) => send((signed) => fetchImage(path, signed), { signal }),
    post: <T>(path: string, body: object, { signal, byRole }: PostOptions = {}) =>
      send(
        (signed) => callApi<T>(path, signed),
        { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal },
        byRole,
      ),
  }
}
