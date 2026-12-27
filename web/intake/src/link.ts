/** What a reset email's link brought: tokens to sign in with, or Supabase's refusal. */
export type Link = { kind: 'tokens'; access_token: string; refresh_token: string } | { kind: 'broken' }

/**
 * Reads the link's answer and removes it from the address. supabase-js could do this itself, but it leaves the tokens
 * in the browser's history and a refusal in the address, where the selected referral belongs.
 */
export function takeLink(): Link | null {
  const hash = new URLSearchParams(location.hash.slice(1))
  const query = new URLSearchParams(location.search)
  const access_token = hash.get('access_token')
  const refused = ['error', 'error_code', 'error_description'].some((name) => hash.get(name) || query.get(name))
  if (!access_token && !refused) return null
  history.replaceState(history.state, '', location.pathname)
  const refresh_token = hash.get('refresh_token')
  // Only reset links are ever sent. Whoever forges one can say so too, so SignedIn asks whose account it may open.
  if (refused || !access_token || !refresh_token || hash.get('type') !== 'recovery') return { kind: 'broken' }
  return { kind: 'tokens', access_token, refresh_token }
}
