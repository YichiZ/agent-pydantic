/** Small per-browser preferences in localStorage; blocked storage just means nothing is remembered. */
export function readPref(key: string): string | null {
  try { return localStorage.getItem(key) } catch { return null }
}

export function writePref(key: string, value: string) {
  try { localStorage.setItem(key, value) } catch { /* storage blocked */ }
}

export function removePref(key: string) {
  try { localStorage.removeItem(key) } catch { /* storage blocked */ }
}

export function readJson<T extends object>(key: string, fallback: T): T {
  try {
    const v = JSON.parse(readPref(key) ?? '')
    return v && typeof v === 'object' ? { ...fallback, ...v } : fallback
  } catch { return fallback }
}

export const PREFS = {
  projectId: 'tutor.projectId',
  sidebar: 'tutor.sidebar',  // 'rail' | 'full'
  chats: 'tutor.chats',  // 'open' | 'closed': the Chats page's panel; unset follows the width
  dock: 'tutor.dock',  // {width, minimized}
  dockStartMinimized: 'tutor.dock.startMinimized',  // '1' | '0'
  lastChat: 'tutor.lastChat',  // + .{userId}.{projectId}: the active thread's id
  theme: 'tutor.theme',  // 'dark' | 'light'; unset follows the OS. Also read in index.html
  limitsNotice: 'tutor.notice.limits-v1',  // '1' once dismissed
} as const
