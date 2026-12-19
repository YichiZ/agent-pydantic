import { describe, expect, it } from 'vitest'
import { chatPath, isKnownPath, matchApp } from './route'

describe('matchApp', () => {
  it('reads /app and /app/chats as Chats on a new chat', () => {
    expect(matchApp('/app')).toEqual({ page: 'chats', chatId: null })
    expect(matchApp('/app/chats')).toEqual({ page: 'chats', chatId: null })
    expect(matchApp('/app/chats/')).toEqual({ page: 'chats', chatId: null })
  })

  it('takes the chat id from /app/chats/:chatId', () => {
    expect(matchApp('/app/chats/abc-123')).toEqual({ page: 'chats', chatId: 'abc-123' })
  })

  it('knows the other pages', () => {
    for (const page of ['kb', 'plan', 'settings', 'profile'] as const) {
      expect(matchApp(`/app/${page}`)).toEqual({ page, chatId: null })
    }
  })

  it('refuses anything else under /app, and paths outside it', () => {
    for (const p of ['/app/nope', '/app/chats/a/b', '/app/kb/x', '/apps', '/login', '/', '/app/learn']) {
      expect(matchApp(p)).toBeNull()
    }
  })
})

describe('chatPath', () => {
  it('links a chat, or a new chat', () => {
    expect(chatPath('c1')).toBe('/app/chats/c1')
    expect(chatPath(null)).toBe('/app/chats')
  })
})

describe('isKnownPath', () => {
  it('accepts the public pages and every app route', () => {
    for (const p of ['/', '/login', '/signup', '/forgot-password', '/app', '/app/kb', '/app/chats/c1']) {
      expect(isKnownPath(p)).toBe(true)
    }
    expect(isKnownPath('/nope')).toBe(false)
    expect(isKnownPath('/app/nope')).toBe(false)
  })
})
