import { describe, expect, it } from 'vitest'
import { groupChapters, suggestChapter, type Chapter } from './learn'

function chapter(name: string, collection: string | null, updated_at?: string): Chapter {
  return {
    source_id: `src-${name}`, source: name, kind: 'web', collection, sort_order: null, chapter: null, words: 900,
    session: updated_at ? { chat_id: `chat-${name}`, updated_at } : null,
  }
}

describe('groupChapters', () => {
  it('groups by collection in list order; no collection is "Added by you"', () => {
    const rows = [chapter('Intro', 'Hello Interview'), chapter('RAG', 'Hello Interview'), chapter('Notes', null)]
    expect(groupChapters(rows).map((g) => [g.title, g.rows.map((r) => r.source)])).toEqual([
      ['Hello Interview', ['Intro', 'RAG']], ['Added by you', ['Notes']],
    ])
  })

  it("puts a book's chapters under its name", () => {
    const book = (c: string) => ({ ...chapter('DDIA.pdf', null), chapter: c })
    expect(groupChapters([chapter('Notes', null), book('1'), book('2')]).map((g) => [g.title, g.rows.length]))
      .toEqual([['Added by you', 1], ['DDIA.pdf', 2]])
  })
})

describe('suggestChapter', () => {
  it('is the session used last, else the first chapter', () => {
    const older = chapter('B', 'c', '2026-12-01'), newer = chapter('D', 'c', '2026-12-05')
    expect(suggestChapter([chapter('A', 'c'), older, newer])).toBe(newer)
    expect(suggestChapter([chapter('A', 'c'), chapter('C', 'c')])?.source).toBe('A')
    expect(suggestChapter([])).toBeNull()
  })
})
