import { describe, expect, it } from 'vitest'
import {
  filesLeft, kbLeft, left, limitMessage, mb, messagesLeft, parseLimit, parseUsage, projectsLeft, resetDate, size,
} from './limits'

const MAX = 26_214_400

describe('left wording', () => {
  it('counts what is left, never what is used', () => {
    expect(messagesLeft({ used: 13, max: 100 })).toBe('87 of 100 messages left this month')
    expect(projectsLeft({ used: 0, max: 2 })).toBe('2 of 2 new projects left this month')
    expect(kbLeft({ used: 0, max: MAX })).toBe('25 of 25 MB left')
    expect(filesLeft({ used: 0, max: MAX })).toBe('Files: 25 of 25 MB left')
  })

  it('says unlimited, never "of null" or NaN', () => {
    expect(messagesLeft({ used: 150, max: null })).toBe('Unlimited messages')
    expect(projectsLeft({ used: 7, max: null })).toBe('Unlimited new projects')
    expect(kbLeft({ used: 7, max: null })).toBe('Unlimited space')
    expect(filesLeft({ used: 7, max: null })).toBe('Files: unlimited')
    expect(left({ used: 7, max: null })).toBe(Infinity)
  })

  it('never goes below zero', () => {
    expect(messagesLeft({ used: 104, max: 100 })).toBe('0 of 100 messages left this month')
  })

  it('shows megabytes with at most one decimal', () => {
    expect(mb(MAX - 12.4 * 1_048_576)).toBe('12.6')
    expect(mb(MAX)).toBe('25')
    expect(mb(0)).toBe('0')
    expect(kbLeft({ used: 12.4 * 1_048_576, max: MAX })).toBe('12.6 of 25 MB left')
  })
})

it('size shows a small file in KB and a large one in MB', () => {
  expect(size(2048)).toBe('2 KB')
  expect(size(10)).toBe('1 KB')
  expect(size(0)).toBe('0 KB')
  expect(size(1_048_575)).toBe('1 MB')
  expect(size(1.44 * 1_048_576)).toBe('1.4 MB')
})

describe('resetDate', () => {
  it('names the UTC day, without the year', () => {
    expect(resetDate('2027-01-01')).toBe('January 1')
    expect(resetDate('2026-12-31T23:00:00Z')).toBe('December 31')
  })
})

describe('the 429 limit shape', () => {
  const body = { error: 'limit', limit: 'messages', used: 100, max: 100, resets_on: '2027-01-01' }

  it('becomes one message', () => {
    const hit = parseLimit(429, body)
    expect(hit).toEqual({ limit: 'messages', used: 100, max: 100, resets_on: '2027-01-01' })
    expect(limitMessage(hit!)).toBe("You've used all 100 messages this month. More on January 1.")
  })

  it('names new projects too', () => {
    expect(limitMessage({ limit: 'projects', used: 2, max: 2, resets_on: '2027-01-01' }))
      .toBe("You've used all 2 new projects this month. More on January 1.")
  })

  it('ignores other statuses and other bodies', () => {
    expect(parseLimit(500, body)).toBeNull()
    expect(parseLimit(429, { error: 'slow down' })).toBeNull()
    expect(parseLimit(429, { ...body, max: '100' })).toBeNull()
    expect(parseLimit(429, null)).toBeNull()
  })
})

describe('parseUsage', () => {
  it('reads my_usage()', () => {
    const raw = {
      plan: 'free', messages: { used: 13, max: 100, resets_on: '2027-01-01' },
      projects: { used: 0, max: 2, resets_on: '2027-01-01' },
      kb_bytes: { used: 0, max: MAX }, file_bytes: { used: 0, max: MAX }, templates: ['agentic-system-design'],
    }
    expect(parseUsage(raw)).toEqual(raw)
  })

  it('reads a premium reply: everything is unlimited', () => {
    const raw = {
      plan: 'premium', messages: { used: 150, max: null, resets_on: '2027-01-01' },
      projects: { used: 5, max: null, resets_on: '2027-01-01' },
      kb_bytes: { used: 2 * MAX, max: null }, file_bytes: { used: 2 * MAX, max: null }, templates: [],
    }
    expect(parseUsage(raw)).toEqual(raw)
    for (const k of ['messages', 'projects', 'kb_bytes', 'file_bytes']) {
      expect(() => parseUsage({ ...raw, [k]: { used: 0 } })).toThrow(/usage/)
      expect(() => parseUsage({ ...raw, [k]: { used: 0, max: '100' } })).toThrow(/usage/)
    }
  })

  it('refuses a malformed reply', () => {
    expect(() => parseUsage({ plan: 'free' })).toThrow(/usage/)
    expect(() => parseUsage(null)).toThrow(/usage/)
  })
})
