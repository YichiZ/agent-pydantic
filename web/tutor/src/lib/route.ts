import { useSyncExternalStore } from 'react'

/** The app's pages. Amplify rewrites every extensionless path to index.html (agents/tutor/README.md, "Deploy"). */
export const PATHS = {
  home: '/',
  login: '/login',
  signup: '/signup',
  forgot: '/forgot-password',
  app: '/app',
} as const

const listeners = new Set<() => void>()

function subscribe(cb: () => void) {
  listeners.add(cb)
  window.addEventListener('popstate', cb)
  return () => {
    listeners.delete(cb)
    window.removeEventListener('popstate', cb)
  }
}

/** The current pathname; re-renders on navigate() and on back/forward. */
export function usePath(): string {
  return useSyncExternalStore(subscribe, () => window.location.pathname)
}

export function navigate(to: string, { replace = false } = {}) {
  if (to === window.location.pathname) {
    window.scrollTo(0, 0)
    return
  }
  if (replace) window.history.replaceState(null, '', to)
  else window.history.pushState(null, '', to)
  window.scrollTo(0, 0)
  listeners.forEach((l) => l())
}
