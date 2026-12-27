// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import html from '../../index.html?raw'
import { PREFS } from './prefs'
import { toggleTheme } from './theme'

const root = document.documentElement
const themeColor = () => document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')!.content

/** Loads the page as a browser would: index.html's head, then its inline script. */
function firstPaint({ osDark }: { osDark: boolean }) {
  vi.stubGlobal('matchMedia', () => ({ matches: osDark }))
  const page = new DOMParser().parseFromString(html, 'text/html')
  document.head.innerHTML = page.head.innerHTML
  new Function(page.querySelector('head script:not([src])')!.textContent!)()
}

describe('theme', () => {
  beforeEach(() => { localStorage.clear(); root.className = '' })
  afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

  it('follows the OS until a choice is saved', () => {
    firstPaint({ osDark: false })
    expect(root.classList.contains('dark')).toBe(false)
    firstPaint({ osDark: true })
    expect(root.classList.contains('dark')).toBe(true)
    expect(localStorage.getItem(PREFS.theme)).toBeNull()
  })

  it.each([['dark', false], ['light', true]] as const)('a saved %s choice wins over the OS', (saved, osDark) => {
    localStorage.setItem(PREFS.theme, saved)
    firstPaint({ osDark })
    expect(root.classList.contains('dark')).toBe(saved === 'dark')
  })

  it('the switch applies and saves, with the same browser colours a reload gives', () => {
    firstPaint({ osDark: false })
    const light = themeColor()
    toggleTheme()
    expect(root.classList.contains('dark')).toBe(true)
    expect(localStorage.getItem(PREFS.theme)).toBe('dark')
    const dark = themeColor()
    expect(dark).not.toBe(light)
    firstPaint({ osDark: false })
    expect(themeColor()).toBe(dark)
    toggleTheme()
    expect(root.classList.contains('dark')).toBe(false)
    expect(localStorage.getItem(PREFS.theme)).toBe('light')
    expect(themeColor()).toBe(light)
  })

  it('works for the visit when storage is blocked', () => {
    const blocked = () => { throw new Error('blocked') }
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked)
    firstPaint({ osDark: true })
    expect(root.classList.contains('dark')).toBe(true)
    toggleTheme()
    expect(root.classList.contains('dark')).toBe(false)
  })
})
