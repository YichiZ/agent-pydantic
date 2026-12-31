import { describe, expect, it } from 'vitest'
import { groupSources, kbCounts, sourceFacts, sourceStatus, type Source } from './kb'

let n = 0
function src(over: Partial<Source>): Source {
  n++
  return {
    id: `s${n}`, project_id: 'p', name: `Lesson ${n}`, kind: 'web', origin: `https://example.com/l/${n}`, status: 'ready',
    byte_size: null, db_bytes: 0, hidden_at: null, meta: { sort_order: n, passages: 10 }, template_source_id: `t${n}`,
    created_at: `2026-12-0${(n % 9) + 1}T00:00:00Z`, ...over,
  }
}

describe('groupSources', () => {
  it('puts starter rows in sort_order and added rows newest first', () => {
    const a = src({ name: 'Tool use', meta: { sort_order: 3 } })
    const b = src({ name: 'Intro', meta: { sort_order: 1 } })
    const c = src({ name: 'Memory', meta: { sort_order: 2 } })
    const old = src({ name: 'old.pdf', kind: 'pdf', template_source_id: null, created_at: '2026-11-01T00:00:00Z' })
    const recent = src({ name: 'new.pdf', kind: 'pdf', template_source_id: null, created_at: '2026-12-10T00:00:00Z' })
    const g = groupSources([a, old, b, recent, c], '')
    expect(g.starter.map((s) => s.name)).toEqual(['Intro', 'Memory', 'Tool use'])
    expect(g.added.map((s) => s.name)).toEqual(['new.pdf', 'old.pdf'])
    expect(g.hidden).toBe(0)
  })

  it('leaves hidden rows out and counts the hidden starter ones', () => {
    const shown = src({ name: 'Shown' })
    const hid = src({ name: 'Hidden', hidden_at: '2026-12-02T00:00:00Z' })
    const g = groupSources([shown, hid], '')
    expect(g.starter.map((s) => s.name)).toEqual(['Shown'])
    expect(g.hidden).toBe(1)
  })

  it('filters by name and domain, ignoring case, and keeps the hidden count', () => {
    const rows = [
      src({ name: 'Agents and Harnesses', origin: 'https://hellointerview.com/a' }),
      src({ name: 'Retrieval', origin: 'https://lilianweng.github.io/r' }),
      src({ name: 'Gone', hidden_at: '2026-12-02T00:00:00Z' }),
    ]
    expect(groupSources(rows, 'HARNESS').starter.map((s) => s.name)).toEqual(['Agents and Harnesses'])
    expect(groupSources(rows, 'lilianweng').starter.map((s) => s.name)).toEqual(['Retrieval'])
    expect(groupSources(rows, 'zzz').starter).toEqual([])
    expect(groupSources(rows, 'zzz').hidden).toBe(1)
  })
})

describe('rows', () => {
  it('names where a row is from, then how much of it is searchable once ready', () => {
    expect(sourceFacts(src({ origin: 'https://www.hellointerview.com/learn/x', meta: { passages: 18 } })))
      .toEqual(['hellointerview.com', '18 passages'])
    expect(sourceFacts(src({ kind: 'pdf', origin: null, byte_size: 2.1 * 1_048_576, meta: { passages: 1 }, db_bytes: 2048 })))
      .toEqual(['2.1 MB PDF', '1 passage', '2 KB of text'])
    expect(sourceFacts(src({ kind: 'pdf', origin: null, byte_size: null, meta: null }))).toEqual(['PDF'])
    expect(sourceFacts(src({ status: 'indexing', db_bytes: 2048 }))).toEqual(['example.com'])
    expect(sourceFacts(src({ origin: 'not a url', meta: {} }))).toEqual([])
  })

  it('names each status', () => {
    expect(['ready', 'pending', 'indexing', 'failed', 'new'].map((status) => sourceStatus(src({ status }))))
      .toEqual(['Ready', 'Pending', 'Indexing…', 'Failed', 'new'])
  })

  it('counts the visible lessons, PDFs and added sources', () => {
    const lessons = Array.from({ length: 11 }, () => src({}))
    expect(kbCounts(lessons)).toBe('11 lessons')
    expect(kbCounts([src({})])).toBe('1 lesson')
    expect(kbCounts([src({ kind: 'pdf' }), src({ template_source_id: null }), src({ hidden_at: 'x' })]))
      .toBe('1 PDF · 1 added')
    expect(kbCounts([])).toBe('No sources yet')
  })
})
