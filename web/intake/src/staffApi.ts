import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { callApi, fetchInTime, NO_API, RequestError, type TO_ANSWER } from './api.ts'
import { apiUrl } from './site.ts'

const NO_ACCESS = 'This account has no access to this site.'
export const ENDED = 'Your session has ended. Sign in again.'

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

export type StaffApi = ReturnType<typeof staffApi>

/** The requests of one user. None is ever sent with another user's token. */
export function staffApi(sb: SupabaseClient, userId: string, { onEnded, onDenied, onSession }: Handlers) {
  const tokenOf = async (): Promise<string> => {
    const { data, error } = await sb.auth.getSession()
    if (data.session?.user.id === userId) return data.session.access_token
    if (!data.session && isUnreachable(error)) throw new RequestError(NO_API)
    if (data.session) onSession(data.session)
    else onEnded(null)
    throw new RequestError(ENDED, 401)
  }

  // A computer whose clock is slow doesn't notice that its token has expired. Requests refused together share a refresh.
  let renewing: Promise<string> | null = null
  const renew = (refused: string) => {
    renewing ??= refresh(refused).finally(() => {
      renewing = null
    })
    return renewing
  }
  const refresh = async (refused: string): Promise<string> => {
    const now = await tokenOf()
    if (now !== refused) return now
    const { error } = await sb.auth.refreshSession()
    if (isUnreachable(error)) throw new RequestError(NO_API)
    // Discarded: there was a sign-out or another tab's refresh meanwhile, and tokenOf tells which.
    if (error && error.name !== 'AuthRefreshDiscardedError') {
      onEnded(refused)
      throw new RequestError(ENDED, 401)
    }
    return tokenOf()
  }

  const send = async <T>(call: (init: RequestInit) => Promise<T>, init: RequestInit): Promise<T> => {
    let token = await tokenOf()
    const signed = () => call({ ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } })
    try {
      return await signed().catch(async (error) => {
        if (!(error instanceof RequestError) || error.status !== 401 || init.signal?.aborted) throw error
        token = await renew(token) // the server did nothing, so even a decision can be sent again
        return signed()
      })
    } catch (error) {
      if (error instanceof RequestError && !init.signal?.aborted) {
        if (error.status === 401) onEnded(token)
        if (error.status === 403) onDenied(token, error.message)
      }
      throw error
    }
  }

  const fetchImage = (path: string, init: RequestInit): Promise<Blob> =>
    fetchInTime(`${apiUrl()}${path}`, init, async (response) => {
      if (!response.ok) throw new RequestError(NO_ACCESS, response.status) // only a 403's text is ever shown
      return response.blob()
    })

  return {
    load: <T>(path: string, init: RequestInit) => send((signed) => callApi<T>(path, signed), init),
    loadImage: (path: string, signal: AbortSignal) => send((signed) => fetchImage(path, signed), { signal }),
    post: <T>(path: string, body: object, { signal, limit }: { signal?: AbortSignal; limit?: typeof TO_ANSWER } = {}) =>
      send(
        (signed) => callApi<T>(path, signed, limit),
        { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal },
      ),
  }
}
