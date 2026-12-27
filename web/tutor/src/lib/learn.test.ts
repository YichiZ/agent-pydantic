import { describe, expect, it } from 'vitest'
import {
  groupChapters, nextChapter, parseLearnView, phaseLabel, progress, viewFromChat, type Chapter, type Phase,
} from './learn'

const skill = (level: number, placed = true) => ({ name: `s${level}`, level, placed, gaps: [] })

function chapter(name: string, collection: string | null, phase?: Phase): Chapter {
  return {
    source_id: `src-${name}`, source: name, kind: 'web', collection, sort_order: null, chapter: null, words: 900,
    session: phase ? { chat_id: `chat-${name}`, phase, goal_level: 4, subskills: [], updated_at: '' } : null,
  }
}

describe('progress', () => {
  it('caps each level at the goal: sum(min(level, goal)) / (n × goal)', () => {
    expect(progress([skill(5), skill(2), skill(0), skill(1)], 4)).toBe((4 + 2 + 0 + 1) / 16)
    expect(progress([skill(5), skill(4)], 5)).toBe(9 / 10)
    expect(progress([], 4)).toBe(0)
  })
})

describe('phaseLabel', () => {
  it('names each phase; the diagnostic says which question you are on, never past the last', () => {
    expect(phaseLabel({ phase: 'diagnostic', diagnostic_checks: 0 })).toBe('Question 1 of 10')
    expect(phaseLabel({ phase: 'diagnostic', diagnostic_checks: 3 })).toBe('Question 4 of 10')
    expect(phaseLabel({ phase: 'diagnostic', diagnostic_checks: 10 })).toBe('Question 10 of 10')
    expect(phaseLabel({ phase: 'learning', diagnostic_checks: 4 })).toBe('Learning')
    expect(phaseLabel({ phase: 'final', diagnostic_checks: 4 })).toBe('Final check')
    expect(phaseLabel({ phase: 'mastered', diagnostic_checks: 4 })).toBe('Mastered')
  })
})

describe('viewFromChat', () => {
  const learn = {
    chapter: null, goal_level: 5, phase: 'learning', turn: 6, review: false, mastered_at: null,
    subskills: [{ name: 'Tokens', sections: ['a'], level: 3, placed: true, gaps: ['Mixes up tokens and words'] }, { name: 'Sampling', sections: [], level: 0, placed: false }],
    checks: [{ kind: 'diagnostic', result: 'pass' }, { kind: 'diagnostic', result: 'fail' }, { kind: 'learn', result: 'pass' }],
    events: [], question_open: true, hint_used: true,
  }

  it('derives the same view /turn returns', () => {
    expect(viewFromChat(learn, true)).toEqual({
      phase: 'learning', goal_level: 5, diagnostic_checks: 2, question_open: true, hint_used: true, next_action: 'answer',
      subskills: [{ name: 'Tokens', level: 3, placed: true, gaps: ['Mixes up tokens and words'] }, { name: 'Sampling', level: 0, placed: false, gaps: [] }],
    })
  })

  it('next_action: start with no messages, review when mastered and not reviewing, else answer or null', () => {
    expect(viewFromChat(learn, false)?.next_action).toBe('start')
    expect(viewFromChat({ ...learn, phase: 'mastered', question_open: false }, true)?.next_action).toBe('review')
    expect(viewFromChat({ ...learn, phase: 'mastered', review: true }, true)?.next_action).toBe('answer')
    expect(viewFromChat({ ...learn, question_open: false }, true)?.next_action).toBeNull()
  })

  it('is null for a plain chat', () => {
    expect(viewFromChat(null, true)).toBeNull()
    expect(viewFromChat({}, true)).toBeNull()
  })
})

describe('parseLearnView', () => {
  it('drops a reply without a known phase and clamps bad fields', () => {
    expect(parseLearnView(null)).toBeNull()
    expect(parseLearnView({ phase: 'nope' })).toBeNull()
    expect(parseLearnView({ phase: 'final', goal_level: 7, subskills: [{ name: 'a', level: 9 }], next_action: 'x' })).toEqual({
      phase: 'final', goal_level: 4, subskills: [{ name: 'a', level: 5, placed: true, gaps: [] }], diagnostic_checks: 0,
      question_open: false, hint_used: false, next_action: null,
    })
  })

  it('keeps only non-empty strings as gaps', () => {
    const gaps = (raw: unknown) => parseLearnView({ phase: 'learning', subskills: [{ name: 'a', gaps: raw }] })?.subskills[0].gaps
    expect(gaps(['one', '', '  ', 3, null, { a: 1 }, 'two'])).toEqual(['one', 'two'])
    expect(gaps('one')).toEqual([])
    expect(gaps(null)).toEqual([])
  })
})

describe('groupChapters', () => {
  it('groups by collection in list order; no collection is "Added by you"', () => {
    const rows = [chapter('Intro', 'Hello Interview'), chapter('RAG', 'Hello Interview'), chapter('Notes', null)]
    expect(groupChapters(rows).map((g) => [g.title, g.rows.map((r) => r.source)])).toEqual([
      ['Hello Interview', ['Intro', 'RAG']], ['Added by you', ['Notes']],
    ])
  })
})

describe('nextChapter', () => {
  it('is the next unmastered chapter after this one, wrapping around', () => {
    const rows = [chapter('A', 'c'), chapter('B', 'c', 'mastered'), chapter('C', 'c', 'learning'), chapter('D', 'c', 'mastered')]
    expect(nextChapter(rows, rows[1])?.source).toBe('C')
    expect(nextChapter(rows, rows[3])?.source).toBe('A')
    expect(nextChapter([rows[1], rows[3]], rows[1])).toBeNull()
  })
})
