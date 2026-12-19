import { useSyncExternalStore } from 'react'

/** The app's pages. Amplify rewrites every extensionless path to index.html (agents/tutor/README.md, "Deploy"). */
export const PATHS = {
  home: '/',
  login: '/login',
  signup: '/signup',
  forgot: '/forgot-password',
  app: '/app',
} as const

/** The signed-in pages (design doc §3.2.5). `/app` itself is Chats. */
export type AppPage = 'chats' | 'learn' | 'kb' | 'plan' | 'settings' | 'profile'
export type AppRoute = { page: AppPage; chatId: string | null }
const PAGES: readonly string[] = ['kb', 'plan', 'settings', 'profile']

/** The app route a path names, by prefix: `/app/chats/:chatId` and `/app/learn/:chatId` carry the chat; anything
 * else under /app is null. */
export function matchApp(path: string): AppRoute | null {
  const parts = path.split('/').filter(Boolean)
  if (parts[0] !== 'app') return null
  const [, page, id, ...rest] = parts
  if (page === undefined) return { page: 'chats', chatId: null }
  if ((page === 'chats' || page === 'learn') && rest.length === 0) return { page: page as AppPage, chatId: id ? decodeURIComponent(id) : null }
  if (PAGES.includes(page) && id === undefined) return { page: page as AppPage, chatId: null }
  return null
}

export const chatPath = (id: string | null) => (id ? `/app/chats/${encodeURIComponent(id)}` : '/app/chats')
export const learnPath = (id: string | null) => (id ? `/app/learn/${encodeURIComponent(id)}` : '/app/learn')

const PUBLIC: readonly string[] = Object.values(PATHS)
export const isKnownPath = (path: string) => PUBLIC.includes(path) || matchApp(path) !== null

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
