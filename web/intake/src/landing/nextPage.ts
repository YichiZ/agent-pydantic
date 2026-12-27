import { selectedId } from '../hash.ts'
import { isLocal, SESSION_KEY } from '../site.ts'

function hasSession(): boolean {
  try {
    return localStorage.getItem(SESSION_KEY) !== null
  } catch {
    return false // storage is blocked, so nobody can be signed in here
  }
}

/** Where the site's root leads instead, or null to stay: an old link to a referral, or the app for someone signed in. */
export function nextPage(): string | null {
  if (selectedId() || isLocal()) return `/viewer/${location.hash}`
  return hasSession() ? '/dashboard/' : null // which checks whether the session still counts
}
