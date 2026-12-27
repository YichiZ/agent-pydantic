import { useSyncExternalStore } from 'react'
import { PREFS, writePref } from './prefs'

// The `dark` class on <html> is the state. index.html's inline script sets it before first paint, from the saved choice
// or else the OS; its key and colours must match these (theme.test.ts runs it).
const isDark = () => document.documentElement.classList.contains('dark')

function subscribe(onChange: () => void) {
  const observer = new MutationObserver(onChange)
  observer.observe(document.documentElement, { attributeFilter: ['class'] })
  return () => observer.disconnect()
}

export const useDark = () => useSyncExternalStore(subscribe, isDark)

export function toggleTheme() {
  const dark = document.documentElement.classList.toggle('dark')
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', dark ? '#12191F' : '#F8F9F7')
  writePref(PREFS.theme, dark ? 'dark' : 'light')
}
