// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ComponentProps } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import type { ChatPane } from '@/components/ChatPane'
import { getLearnChat, listChapters, startLearn, type Chapter, type LearnView } from '@/lib/learn'
import { sendMessage } from '@/lib/send'
import { Learn } from './Learn'

vi.mock('@/lib/learn', async (load) => ({
  ...await load<typeof import('@/lib/learn')>(),
  listChapters: vi.fn(), getLearnChat: vi.fn(), startLearn: vi.fn(),
}))
vi.mock('@/lib/send', async (load) => ({ ...await load<typeof import('@/lib/send')>(), sendMessage: vi.fn() }))
// The conversation itself is ChatPane's (tested there): here only what Learn hands it.
vi.mock('@/components/ChatPane', () => ({
  ChatPane: ({ actions, instead, chatId }: ComponentProps<typeof ChatPane>) => (
    <div data-testid="pane" data-chat={chatId}>{actions?.(() => {})}{instead?.(() => {}) ?? <textarea aria-label="Message" />}</div>
  ),
}))

afterEach(() => { cleanup(); vi.clearAllMocks() })

const sb = {} as SupabaseClient
const PROJECT = { id: 'p1', name: 'Agentic system design' }
const view = (over: Partial<LearnView> = {}): LearnView => ({
  phase: 'learning', goal_level: 5, diagnostic_checks: 3, question_open: true, hint_used: false, next_action: 'answer', rounds: [[]], second_try: false, reviews: [],
  subskills: [{ name: 'Tokens', level: 3, placed: true, gaps: [] }], ...over,
})
const chapter = (name: string, session: Chapter['session'] = null): Chapter => ({
  source_id: `src-${name}`, source: name, kind: 'web', collection: 'Hello Interview', sort_order: 1, chapter: null, words: 900, session,
})
const ROWS = [
  chapter('Intro', { chat_id: 'l1', phase: 'mastered', goal_level: 4, subskills: [], updated_at: '' }),
  chapter('RAG'),
]

function renderLearn(chatId: string | null) {
  return render(<Learn sb={sb} project={PROJECT} userId="u" email="a@b.co" usage={null} chatId={chatId} onTurnDone={() => {}} />)
}

describe('Learn page', () => {
  it('lists chapters and, with none unfinished, suggests the first not started', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    renderLearn(null)
    expect(await screen.findByRole('button', { name: 'Intro, mastered' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'RAG, not started' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'RAG' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Start chapter' }))
    expect(screen.getByRole('radio', { name: /Solid/ })).toBeTruthy()
  })

  it('offers to continue the unfinished session used last', async () => {
    const at = (chat_id: string, updated_at: string): Chapter['session'] =>
      ({ chat_id, phase: 'learning', goal_level: 4, subskills: [{ name: 'Tokens', level: 2, placed: true }], updated_at })
    vi.mocked(listChapters).mockResolvedValue([...ROWS, chapter('Old', at('l3', '2026-12-01')), chapter('Recent', at('l4', '2026-12-05'))])
    renderLearn(null)
    expect(await screen.findByRole('heading', { name: 'Recent' })).toBeTruthy()
    expect(screen.getByText('50% to goal')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(window.location.pathname).toBe('/app/learn/l4')
  })

  it('says so when there is no chapter, or none left to master', async () => {
    vi.mocked(listChapters).mockResolvedValue([])
    renderLearn(null)
    expect(await screen.findByText('Chapters you add will open here.')).toBeTruthy()
    cleanup()
    vi.mocked(listChapters).mockResolvedValue([ROWS[0]])
    renderLearn(null)
    expect(await screen.findByText('Every chapter is mastered. Pick one to review it.')).toBeTruthy()
  })

  it('a new chapter: goal Solid by default, Start creates the session and sends the opening turn', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    vi.mocked(startLearn).mockResolvedValue('l2')
    vi.mocked(sendMessage).mockResolvedValue({
      chatId: 'l2', reply: 'Q1?', mode: 'answer', suggestions: [], quizSection: null, learn: view({ phase: 'diagnostic' }),
    })
    vi.mocked(getLearnChat).mockResolvedValue({ id: 'l2', title: 'RAG', answers: [], view: view({ phase: 'diagnostic' }) })
    renderLearn(null)
    fireEvent.click(await screen.findByRole('button', { name: 'RAG, not started' }))
    expect((screen.getByRole('radio', { name: /Solid/ }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('radio', { name: /Full mastery/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await waitFor(() => expect(sendMessage).toHaveBeenCalled())
    expect(startLearn).toHaveBeenCalledWith(sb, 'src-RAG', null, 5)
    expect(vi.mocked(sendMessage).mock.calls[0][0]).toMatchObject({ chatId: 'l2', text: "Let's begin.", via: 'starter' })
    await waitFor(() => expect(window.location.pathname).toBe('/app/learn/l2'))
  })

  it('an open question: skill map, Learn buttons and the input', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    vi.mocked(getLearnChat).mockResolvedValue({ id: 'l1', title: 'Intro', answers: [], view: view() })
    renderLearn('l1')
    expect(await screen.findByRole('group', { name: 'Learn actions' })).toBeTruthy()
    expect(screen.getAllByRole('region', { name: 'Skill map' }).length).toBeGreaterThan(0)
    expect(screen.getByRole('textbox', { name: 'Message' })).toBeTruthy()
  })

  it('mastered: the input is replaced by Review and Next chapter', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    vi.mocked(getLearnChat).mockResolvedValue({
      id: 'l1', title: 'Intro', answers: [], view: view({ phase: 'mastered', question_open: false, next_action: 'review' }),
    })
    renderLearn('l1')
    expect(await screen.findByRole('button', { name: 'Review this chapter' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Next chapter' })).toBeTruthy()
    expect(screen.queryByRole('textbox', { name: 'Message' })).toBeNull()
  })

  it('a session with no messages (started over) shows Start with its goal kept', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    vi.mocked(getLearnChat).mockResolvedValue({ id: 'l1', title: 'Intro', answers: [], view: view({ next_action: 'start', question_open: false }) })
    renderLearn('l1')
    expect(await screen.findByText('Full mastery (5/5)')).toBeTruthy()
    expect(screen.queryByRole('radio')).toBeNull()
    expect(screen.getByRole('button', { name: 'Start' })).toBeTruthy()
  })

  it('shows a load error', async () => {
    vi.mocked(listChapters).mockRejectedValue(new Error('learn_chapters failed'))
    renderLearn(null)
    expect((await screen.findByRole('alert')).textContent).toBe('learn_chapters failed')
  })
})
