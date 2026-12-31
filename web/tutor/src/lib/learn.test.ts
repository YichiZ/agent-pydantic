import { describe, expect, it } from 'vitest'
import { answerHistory,
  groupChapters, nextChapter, parseLearnView, phaseLabel, progress, round, suggestChapter, viewFromChat, type Chapter, type Phase,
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
    expect((['diagnostic', 'learning', 'final', 'mastered'] as const).map(phaseLabel))
      .toEqual(['Finding your gaps', 'Closing your gaps', 'Final check', 'Mastered'])
  })
})

describe('round', () => {
  const checks = (count: number, over: Record<number, object> = {}) =>
    Array.from({ length: count }, (_, i) => ({ kind: 'practice', result: 'correct', turn: i + 2, ...over[i] }))
  const of = (learn: object) => viewFromChat({ phase: 'learning', ...learn }, true)!
  it('ends where the server says, and leaves second tries out', () => {
    const miss = { result: 'wrong', retry_due: true }
    const view = of({ checks: checks(18, { 10: miss, 11: { retry: true }, 17: miss }), round_ends: [10, 16] })
    expect(view.rounds.map((r) => r.length)).toEqual([10, 5, 2])
    expect(view.rounds[1]).toEqual(['wrong', 'correct', 'correct', 'correct', 'correct'])
    expect(view.second_try).toBe(true)
    expect(round(view)).toEqual({ number: 3, done: 2, justFinished: false })
    expect(round(of({ checks: checks(16, { 10: { retry: true } }), round_ends: [10, 16] }))).toEqual({ number: 3, done: 0, justFinished: true })
  })
  it('counts tens in a session saved without round_ends', () => {
    const at = (n: number) => round(of({ checks: checks(n) }))
    expect(at(4)).toEqual({ number: 1, done: 4, justFinished: false })
    expect(at(8)).toEqual({ number: 1, done: 8, justFinished: false })
    expect(at(10)).toEqual({ number: 2, done: 0, justFinished: true })
    expect(of({ checks: checks(10) }).rounds[0]).toHaveLength(10)
  })
  it('a /turn reply, without the checks, is an empty first round', () => {
    expect(round(parseLearnView({ phase: 'diagnostic' })!)).toEqual({ number: 1, done: 0, justFinished: false })
  })
  it('survives round_ends it cannot use', () => {
    expect(of({ checks: checks(3), round_ends: ['x', 99, 2] }).rounds.map((r) => r.length)).toEqual([2, 1])
  })
  it('reads saved reviews field by field', () => {
    const view = viewFromChat({ phase: 'learning', checks: [], reviews: [{ round: 1, items: [{ question: 'Q?', result: 'odd' }] }] }, true)
    expect(view?.reviews).toEqual([{ round: 1, items: [
      { question: 'Q?', reply: '', result: 'wrong', answer: '', missing: '', raised: false }] }])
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
      phase: 'learning', goal_level: 5, diagnostic_checks: 2, question_open: true, hint_used: true, next_action: 'answer', rounds: [['pass', 'fail', 'pass']], second_try: false, reviews: [],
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
      question_open: false, hint_used: false, next_action: null, rounds: [[]], second_try: false, reviews: [],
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

  it("puts a book's chapters under its name", () => {
    const book = (c: string) => ({ ...chapter('DDIA.pdf', null), chapter: c })
    expect(groupChapters([chapter('Notes', null), book('1'), book('2')]).map((g) => [g.title, g.rows.length]))
      .toEqual([['Added by you', 1], ['DDIA.pdf', 2]])
  })
})

describe('suggestChapter', () => {
  const at = (c: Chapter, updated_at: string): Chapter => ({ ...c, session: { ...c.session!, updated_at } })
  it('is the unfinished session used last, else the first chapter not started', () => {
    const done = at(chapter('A', 'c', 'mastered'), '2026-12-09')
    const older = at(chapter('B', 'c', 'learning'), '2026-12-01'), newer = at(chapter('D', 'c', 'final'), '2026-12-05')
    expect(suggestChapter([done, older, chapter('C', 'c'), newer])).toBe(newer)
    expect(suggestChapter([done, chapter('C', 'c'), chapter('E', 'c')])?.source).toBe('C')
    expect(suggestChapter([done])).toBeNull()
    expect(suggestChapter([])).toBeNull()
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

describe('answerHistory', () => {
  const said = (...texts: string[]) => texts.map((text, ord) => ({ ord, role: ord % 2 ? 'assistant' as const : 'user' as const, text }))
  const rows = said("Let's begin.", 'Ten questions.\n\nWhat is a token?', 'A word.', 'Noted.\n\nWhy sample?',
    'Give me a hint.', 'Think of dice.', 'For variety.', 'Right.\n\n```example\nCase: C\n\n1. App: a\n```\nWhat happens here?', 'It stops.', 'Yes.')
  const checks = [{ turn: 2, result: 'partial', kind: 'diagnostic' }, { turn: 4, result: 'correct', kind: 'diagnostic' },
    { turn: 5, result: 'wrong', kind: 'practice' }]

  const flat = (learn: object) => answerHistory(learn, rows).flatMap((r) => r.answers)

  it('pairs each graded answer with its question, past hints and worked examples, opening grades included', () => {
    expect(flat({ checks }).map((a) => [a.question, a.reply, a.result])).toEqual([
      ['What is a token?', 'A word.', 'partial'], ['Why sample?', 'For variety.', 'correct'], ['What happens here?', 'It stops.', 'wrong']])
  })
  it('takes a reviewed round from its review and shows an unreviewed finished round with its grades', () => {
    const ten = Array.from({ length: 11 }, () => checks[0])
    const item = { question: 'Q', reply: 'R', result: 'correct', answer: 'Real', missing: '', raised: true }
    expect(flat({ checks: ten, reviews: [{ round: 1, items: Array(10).fill(item) }] })[9]).toEqual({ ...item, retry: false })
    expect(flat({ checks: ten })[9].result).toBe('partial')
  })
  it('keeps second tries in their round, out of the review pairing', () => {
    const item = (question: string) => ({ question, reply: 'R', result: 'correct', answer: 'Real', missing: '', raised: false })
    const history = answerHistory({ checks: [checks[0], { ...checks[1], retry: true }, checks[2], checks[2]], round_ends: [3],
      reviews: [{ round: 1, items: [item('one'), item('two')] }] }, rows)
    expect(history.map((r) => [r.number, r.finished, r.answers.map((a) => [a.question, a.retry])])).toEqual([
      [1, true, [['one', false], ['Why sample?', true], ['two', false]]], [2, false, [['What happens here?', false]]]])
  })
  it('is empty for a plain chat', () => expect(answerHistory(null, rows)).toEqual([]))
})
