import { describe, expect, it } from 'vitest'
import { CITE_HREF, citeLabel, isCitation, linkBareCitations, parseGrade } from './answer'

describe('linkBareCitations', () => {
  it('links bare PDF citations', () => {
    expect(linkBareCitations('Use a queue [Book › Ch 2 › Queues, p. 12].'))
      .toBe(`Use a queue [Book › Ch 2 › Queues, p. 12](${CITE_HREF}).`)
    expect(linkBareCitations('[A › B, pp. 12–14] and [C › D, p. 3]'))
      .toBe(`[A › B, pp. 12–14](${CITE_HREF}) and [C › D, p. 3](${CITE_HREF})`)
  })

  it('leaves web citations, plain brackets and reference links alone', () => {
    const web = '[Site › Page › 2) Actions](https://example.com/a)'
    expect(linkBareCitations(web)).toBe(web)
    const link = '[Caching Guide › Eviction](https://x.org/a%20%281%29)'  // a user link's passage (step 6)
    expect(linkBareCitations(link)).toBe(link)
    expect(isCitation('Caching Guide › Caching Guide')).toBe(true)
    expect(linkBareCitations('an array [0, 1] here')).toBe('an array [0, 1] here')
    expect(linkBareCitations('[A › B, p. 1][C › D, p. 2]')).toBe('[A › B, p. 1](#cite)[C › D, p. 2](#cite)')
    expect(linkBareCitations('`x = [a › b]` and\n```\ny = [c › d]\n```')).toBe('`x = [a › b]` and\n```\ny = [c › d]\n```')
  })
})

describe('citeLabel', () => {
  it('keeps the last segment and its page suffix', () => {
    expect(citeLabel('Book › Chapter › Section, p. 12')).toBe('Section, p. 12')
    expect(citeLabel('Book › Section, pp. 12–14')).toBe('Section, pp. 12–14')
    expect(citeLabel('Hello Interview › Support Agent › 2) The agent acts')).toBe('2) The agent acts')
    expect(citeLabel('No path')).toBe('No path')
  })
})

describe('parseGrade', () => {
  it.each([[0, '**0/2 — Missed.** Not quite.'], [1, '**1/2 — Partial.** You’re right that…'], [2, '**2/2 Got it!** Yes.'], [0, '**Score: 0/2.** Speed could matter.'],
    [2, '**Score: 2/2** Exactly.']])(
    'reads score %i', (score, text) => {
      const out = parseGrade(text)
      expect(out.score).toBe(score)
      expect(out.body).not.toMatch(/\/2/)
      expect(out.body.startsWith('**')).toBe(false)
    })

  it('returns the text unchanged when there is no grade', () => {
    for (const text of ['Plain answer.', '**Bold** start', 'Score was **1/2 — Partial.** mid-text', '**3/2** nope', '**1/2** of the tank is full.', '**2/2 = 1**, so']) {
      expect(parseGrade(text)).toEqual({ score: null, body: text })
    }
  })
})
