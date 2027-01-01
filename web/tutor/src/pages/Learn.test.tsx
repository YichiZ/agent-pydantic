// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ComponentProps } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import type { ChatPane } from '@/components/ChatPane'
import { getLearnChat, listChapters, startLearn, type Chapter, type LearnChat } from '@/lib/learn'
import { sendMessage } from '@/lib/send'
import { Learn } from './Learn'

vi.mock('@/lib/learn', async (load) => ({
  ...await load<typeof import('@/lib/learn')>(),
  listChapters: vi.fn(), getLearnChat: vi.fn(), startLearn: vi.fn(),
}))
vi.mock('@/lib/send', async (load) => ({ ...await load<typeof import('@/lib/send')>(), sendMessage: vi.fn() }))
// The conversation itself is ChatPane's (tested there): here only what Learn hands it.
vi.mock('@/components/ChatPane', () => ({
  ChatPane: ({ chatId }: ComponentProps<typeof ChatPane>) => <div data-testid="pane" data-chat={chatId} />,
}))

afterEach(() => { cleanup(); vi.clearAllMocks() })

const sb = {} as SupabaseClient
const PROJECT = { id: 'p1', name: 'Agentic system design' }
const session = (chat_id: string, updated_at = ''): Chapter['session'] => ({ chat_id, updated_at })
const chapter = (name: string, session: Chapter['session'] = null): Chapter => ({
  source_id: `src-${name}`, source: name, kind: 'web', collection: 'Hello Interview', sort_order: 1, chapter: null, words: 900, session,
})
const ROWS = [chapter('Intro', session('l1')), chapter('RAG')]
const learnChat = (over: Partial<LearnChat> = {}): LearnChat => ({ id: 'l1', title: 'Intro', isLearn: true, started: true, ...over })
const SENT = { chatId: 'l1', reply: 'Q1?', mode: 'answer' as const, suggestions: [], quizSection: null }

function renderLearn(chatId: string | null) {
  return render(<Learn sb={sb} project={PROJECT} userId="u" email="a@b.co" usage={null} chatId={chatId} onTurnDone={() => {}} />)
}

describe('Learn page', () => {
  it('lists the chapters and offers to continue the session used last', async () => {
    vi.mocked(listChapters).mockResolvedValue([...ROWS, chapter('Old', session('l3', '2026-12-01')), chapter('Recent', session('l4', '2026-12-05'))])
    renderLearn(null)
    expect(await screen.findByRole('button', { name: 'Intro, started' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'RAG, not started' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Recent' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(window.location.pathname).toBe('/app/learn/l4')
  })

  it('says so when there is no chapter', async () => {
    vi.mocked(listChapters).mockResolvedValue([])
    renderLearn(null)
    expect(await screen.findByText('Chapters you add will open here.')).toBeTruthy()
  })

  it('a new chapter: Start creates the session and sends the opening turn', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    vi.mocked(startLearn).mockResolvedValue('l2')
    vi.mocked(sendMessage).mockResolvedValue({ ...SENT, chatId: 'l2' })
    vi.mocked(getLearnChat).mockResolvedValue(learnChat({ id: 'l2', title: 'RAG' }))
    renderLearn(null)
    fireEvent.click(await screen.findByRole('button', { name: 'RAG, not started' }))
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await waitFor(() => expect(sendMessage).toHaveBeenCalled())
    expect(startLearn).toHaveBeenCalledWith(sb, 'src-RAG', null)
    expect(vi.mocked(sendMessage).mock.calls[0][0]).toMatchObject({ chatId: 'l2', text: "Let's begin.", via: 'starter' })
    await waitFor(() => expect(window.location.pathname).toBe('/app/learn/l2'))
  })

  it('Start over asks first, keeps its dialog open on an error, then goes back to Start', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    vi.mocked(getLearnChat).mockResolvedValueOnce(learnChat()).mockResolvedValue(learnChat({ started: false }))
    vi.mocked(sendMessage).mockRejectedValueOnce(new Error('this chat is still answering')).mockResolvedValue(SENT)
    renderLearn('l1')
    expect(await screen.findByTestId('pane')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Start over' }))
    const confirm = () => fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Start over' }))
    expect(sendMessage).not.toHaveBeenCalled()
    confirm()
    expect((await screen.findByRole('alert')).textContent).toBe('this chat is still answering')
    confirm()
    expect(await screen.findByRole('button', { name: 'Start' })).toBeTruthy()
    expect(vi.mocked(sendMessage).mock.calls[1][0]).toMatchObject({ chatId: 'l1', button: 'start_over', via: 'button' })
    expect(screen.queryByTestId('pane')).toBeNull()
  })

  it('a plain chat is not opened as a session', async () => {
    vi.mocked(listChapters).mockResolvedValue(ROWS)
    vi.mocked(getLearnChat).mockResolvedValue(learnChat({ isLearn: false }))
    renderLearn('l1')
    expect(await screen.findByText("This chat isn't a Learn session.")).toBeTruthy()
  })

  it('shows a load error', async () => {
    vi.mocked(listChapters).mockRejectedValue(new Error('learn_chapters failed'))
    renderLearn(null)
    expect((await screen.findByRole('alert')).textContent).toBe('learn_chapters failed')
  })
})
