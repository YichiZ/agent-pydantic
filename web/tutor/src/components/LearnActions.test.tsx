// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { LearnView } from '@/lib/learn'
import { LearnActions, Mastered } from './LearnActions'
import { SkillMap } from './SkillMap'

afterEach(cleanup)

const VIEW: LearnView = {
  phase: 'diagnostic', goal_level: 4, diagnostic_checks: 2, question_open: true, hint_used: false, next_action: 'answer',
  subskills: [
    { name: 'Tokens', level: 4, placed: true, gaps: [] }, { name: 'Sampling', level: 2, placed: true, gaps: ['Thinks top-p is a count', 'Cannot say what temperature changes'] },
    { name: 'Prompting', level: 0, placed: false, gaps: [] },
  ],
}

describe('SkillMap', () => {
  it('shows the phase, overall progress to the goal and each subskill', () => {
    render(<SkillMap view={VIEW} />)
    const map = screen.getByRole('region', { name: 'Skill map' })
    expect(map.textContent).toContain('Question 3 of 10')
    expect(map.textContent).toContain('50%')  // (4 + 2 + 0) / (3 × 4)
    expect(within(map).getByRole('img', { name: 'Tokens: level 4 of 5, can do on their own' }).textContent).toContain('4/5')
    expect(within(map).getByRole('img', { name: 'Prompting: not placed yet' }).textContent).toContain('not placed')
  })

  it('lists open gaps under their subskill, outside its label, once the diagnostic is over', () => {
    const { rerender } = render(<SkillMap view={{ ...VIEW, phase: 'learning' }} />)
    const gaps = screen.getByRole('list', { name: 'Gaps in Sampling' })
    expect(within(gaps).getAllByRole('listitem').map((g) => g.textContent)).toEqual(VIEW.subskills[1].gaps)
    // An img hides its content from screen readers, so the gaps must not be inside it.
    expect(gaps.closest('[role="img"], [aria-label^="Sampling:"]')).toBeNull()
    expect(screen.getAllByRole('list', { name: /^Gaps in/ })).toHaveLength(1)

    rerender(<SkillMap view={{ ...VIEW, phase: 'final' }} />)
    expect(screen.getByRole('list', { name: 'Gaps in Sampling' })).toBeTruthy()
    for (const phase of ['diagnostic', 'mastered'] as const) {
      rerender(<SkillMap view={{ ...VIEW, phase }} />)
      expect(screen.queryByRole('list', { name: /^Gaps in/ })).toBeNull()
    }
  })

  it('collapses to its one line and opens again', () => {
    render(<SkillMap view={VIEW} open={false} />)
    const toggle = screen.getByRole('button', { name: /Skill map/ })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryAllByRole('listitem')).toHaveLength(0)
    fireEvent.click(toggle)
    expect(screen.getAllByRole('listitem')).toHaveLength(3)
  })
})

describe('LearnActions', () => {
  it('sends button ids, and Hint is off once used', () => {
    const onSend = vi.fn()
    const { rerender } = render(<LearnActions view={VIEW} onSend={onSend} />)
    fireEvent.click(screen.getByRole('button', { name: "I don't know" }))
    fireEvent.click(screen.getByRole('button', { name: 'Hint' }))
    fireEvent.click(screen.getByRole('button', { name: 'Just tell me' }))
    expect(onSend.mock.calls.map(([o]) => o.button)).toEqual(['idk', 'hint', 'just_tell_me'])
    expect(onSend.mock.calls[0][0]).toEqual({ text: "I don't know.", via: 'button', button: 'idk' })

    rerender(<LearnActions view={{ ...VIEW, hint_used: true }} onSend={onSend} />)
    const hint = screen.getByRole('button', { name: 'Hint' })
    expect(hint.getAttribute('aria-disabled')).toBe('true')
    fireEvent.click(hint)
    expect(onSend).toHaveBeenCalledTimes(3)
  })

  it('shows nothing when no question is open', () => {
    const { container } = render(<LearnActions view={{ ...VIEW, question_open: false }} onSend={vi.fn()} />)
    expect(container.textContent).toBe('')
  })
})

describe('Mastered', () => {
  it('offers Review (a turn) and Next chapter when there is one', () => {
    const onSend = vi.fn()
    const next = vi.fn()
    const { rerender } = render(<Mastered onSend={onSend} next={next} />)
    fireEvent.click(screen.getByRole('button', { name: 'Review this chapter' }))
    expect(onSend).toHaveBeenCalledWith({ text: 'Review this chapter.', via: 'button', button: 'review' })
    fireEvent.click(screen.getByRole('button', { name: 'Next chapter' }))
    expect(next).toHaveBeenCalled()
    rerender(<Mastered onSend={onSend} next={null} />)
    expect(screen.queryByRole('button', { name: 'Next chapter' })).toBeNull()
  })
})
