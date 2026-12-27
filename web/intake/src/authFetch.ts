const LONGEST_MS = 10_000

/**
 * What supabase-js sends its requests with. By itself it waits for ever, and it ends the session when a refresh is
 * answered with 429. A thrown TypeError is "unreachable" to it, which keeps the session.
 */
export const authFetch: typeof fetch = async (input, init) => {
  const response = await fetch(input, { ...init, signal: AbortSignal.timeout(LONGEST_MS) })
  const passing = response.status === 429 || response.status >= 500
  if (passing && String(input).includes('grant_type=refresh_token')) throw new TypeError(`Refresh answered ${response.status}`)
  return response
}
