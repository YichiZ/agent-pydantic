import { describe, expect, it } from 'vitest'
import { groupSources, kbCounts, sourceStatus, sourceSubtitle, type Source } from './kb'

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
  it('subtitles a link with its domain and a PDF with its size', () => {
    expect(sourceSubtitle(src({ origin: 'https://www.hellointerview.com/learn/x' }))).toBe('hellointerview.com')
    expect(sourceSubtitle(src({ kind: 'pdf', origin: null, byte_size: 2.1 * 1_048_576 }))).toBe('2.1 MB')
    expect(sourceSubtitle(src({ kind: 'pdf', origin: null, byte_size: null }))).toBe('PDF')
    expect(sourceSubtitle(src({ kind: 'pdf', origin: null, byte_size: 2048 }))).toBe('2 KB')
    expect(sourceSubtitle(src({ origin: 'not a url' }))).toBe('')
  })

  it('says how many passages a ready source has', () => {
    expect(sourceStatus(src({ meta: { passages: 18 } }))).toBe('Ready · 18 passages')
    expect(sourceStatus(src({ meta: { passages: 1 } }))).toBe('Ready · 1 passage')
    expect(sourceStatus(src({ meta: {} }))).toBe('Ready')
    expect(sourceStatus(src({ meta: { passages: 40 }, db_bytes: 1_572_864 }))).toBe('Ready · 40 passages · 1.5 MB')
    expect(sourceStatus(src({ meta: { passages: 2 }, db_bytes: 2048 }))).toBe('Ready · 2 passages · 2 KB')
    expect(sourceStatus(src({ status: 'indexing' }))).toBe('Indexing…')
    expect(sourceStatus(src({ status: 'pending' }))).toBe('Pending')
    expect(sourceStatus(src({ status: 'failed' }))).toBe('Failed')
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
