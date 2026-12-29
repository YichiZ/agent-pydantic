// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import { useState, type ComponentProps, type ReactNode } from 'react'
import { getTurnState, HINT_TEXT, listMessages, parseTurnState, type Message, type TurnState } from '@/lib/chats'
import { SendError, sendMessage, type SendResult } from '@/lib/send'
import { ChatPane } from './ChatPane'

vi.mock('@/lib/chats', async (orig) => ({
  ...(await orig<typeof import('@/lib/chats')>()),
  listMessages: vi.fn(),
  getTurnState: vi.fn(),
}))
vi.mock('@/lib/send', async (orig) => ({
  ...(await orig<typeof import('@/lib/send')>()),
  prewarm: vi.fn(),
  sendMessage: vi.fn(),
}))
// The scroller needs layout APIs jsdom lacks; plain divs are enough here.
vi.mock('@/components/ui/message-scroller', () => {
  const Div = ({ children }: { children?: ReactNode }) => <div>{children}</div>
  return {
    MessageScrollerProvider: Div, MessageScroller: Div, MessageScrollerViewport: Div,
    MessageScrollerContent: Div, MessageScrollerItem: Div, MessageScrollerButton: () => null,
  }
})

function deferred<T>() {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}

const msg = (ord: number, text: string): Message => ({ ord, role: 'assistant', text })
const sb = {} as SupabaseClient
const props = { sb, projectId: 'p', userId: 'u', onChatCreated: vi.fn(), onTurnDone: vi.fn() }
const box = () => screen.getByLabelText('Message') as HTMLTextAreaElement

function typeAndSend(text: string) {
  fireEvent.change(box(), { target: { value: text } })
  fireEvent.keyDown(box(), { key: 'Enter' })
}

beforeEach(() => {
  vi.mocked(listMessages).mockReset()
  vi.mocked(sendMessage).mockReset()
  vi.mocked(getTurnState).mockReset().mockResolvedValue({})
})
afterEach(cleanup)

describe('ChatPane switching chats mid-send', () => {
  it("doesn't show A's pending bubble or lock B, and restores A's text when A's send fails", async () => {
    vi.mocked(listMessages).mockImplementation(async (_sb, id) => [msg(1, `history of ${id}`)])
    const send = deferred<SendResult>()
    vi.mocked(sendMessage).mockReturnValue(send.promise)

    const view = render(<ChatPane {...props} chatId="A" />)
    await screen.findByText('history of A')
    typeAndSend('question for A')
    expect(screen.getByText('Thinking')).toBeTruthy()
    expect(box().disabled).toBe(false)  // only Send is blocked, so focus stays in the box
    expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(true)

    view.rerender(<ChatPane {...props} chatId="B" />)
    await screen.findByText('history of B')
    expect(screen.queryByText('Thinking')).toBeNull()
    expect(box().disabled).toBe(false)
    expect(box().value).toBe('')

    await act(async () => send.reject(new SendError('model failed', 'A')))
    expect(screen.queryByText(/didn't answer/)).toBeNull()

    view.rerender(<ChatPane {...props} chatId="A" />)
    await screen.findByText('history of A')
    expect(box().value).toBe('question for A')
    expect(box().disabled).toBe(false)
  })

  it("a late re-read of A doesn't overwrite B's messages", async () => {
    const lateA = deferred<Message[]>()
    let aReads = 0
    vi.mocked(listMessages).mockImplementation(async (_sb, id) => {
      if (id === 'A' && ++aReads === 2) return lateA.promise  // the re-read after the send
      return [msg(1, `history of ${id}`)]
    })
    vi.mocked(sendMessage).mockResolvedValue(result())

    const view = render(<ChatPane {...props} chatId="A" />)
    await screen.findByText('history of A')
    typeAndSend('question for A')
    await act(async () => {})  // the send resolves; the re-read of A is now in flight

    view.rerender(<ChatPane {...props} chatId="B" />)
    await screen.findByText('history of B')
    await act(async () => lateA.resolve([msg(1, 'late A history')]))
    expect(screen.queryByText('late A history')).toBeNull()
    expect(screen.getByText('history of B')).toBeTruthy()
  })
})

describe('ChatPane first send of a new chat', () => {
  it('keeps the error when a failed send created the chat and the pane moves to it', async () => {
    vi.mocked(listMessages).mockResolvedValue([])
    vi.mocked(sendMessage).mockRejectedValue(new SendError('model failed', 'N'))
    const onChatCreated = vi.fn()

    const view = render(<ChatPane {...props} chatId={null} onChatCreated={onChatCreated} />)
    typeAndSend('first question')
    await act(async () => {})
    expect(onChatCreated).toHaveBeenCalledWith('N')

    view.rerender(<ChatPane {...props} chatId="N" onChatCreated={onChatCreated} />)
    await act(async () => {})
    expect(screen.getByRole('alert').textContent).toMatch(/didn't answer: model failed/)
    expect(box().value).toBe('first question')
  })
})

describe('ChatPane failed first send, wired like App', () => {
  function Host() {
    const [chatId, setChatId] = useState<string | null>(null)
    return <ChatPane {...props} chatId={chatId} onChatCreated={setChatId} />
  }

  it('keeps the unsent question on screen so it can be resent', async () => {
    vi.mocked(listMessages).mockResolvedValue([])
    vi.mocked(sendMessage).mockRejectedValue(new SendError('the tutor is misconfigured', 'N'))
    render(<Host />)
    typeAndSend('my first question')
    await act(async () => {})
    await act(async () => {})
    expect(box().value).toBe('my first question')
    expect(box().disabled).toBe(false)
    expect(screen.getByRole('alert').textContent).toMatch(/the tutor is misconfigured/)
    // and in the conversation, marked unanswered, instead of "No messages yet."
    expect(screen.queryByText('No messages yet.')).toBeNull()
    expect(screen.getAllByText('my first question').some((el) => el.tagName !== 'TEXTAREA')).toBe(true)
    expect(screen.getByText(/Not answered/)).toBeTruthy()
  })

  it('the unanswered bubble goes away when the question is sent again', async () => {
    vi.mocked(listMessages).mockResolvedValue([])
    vi.mocked(sendMessage).mockRejectedValueOnce(new SendError('boom', 'N'))
    render(<Host />)
    typeAndSend('my first question')
    await act(async () => {})
    await act(async () => {})
    const again = deferred<SendResult>()
    vi.mocked(sendMessage).mockReturnValueOnce(again.promise)
    fireEvent.keyDown(box(), { key: 'Enter' })
    expect(screen.queryByText(/Not answered/)).toBeNull()
    expect(screen.getByText('Thinking')).toBeTruthy()
  })
})

describe('ChatPane switching projects', () => {
  it("a new-chat draft stays with its project", async () => {
    const view = render(<ChatPane {...props} projectId="A" chatId={null} />)
    fireEvent.change(box(), { target: { value: 'draft for A' } })
    view.rerender(<ChatPane {...props} projectId="B" chatId={null} />)
    expect(box().value).toBe('')
    view.rerender(<ChatPane {...props} projectId="A" chatId={null} />)
    expect(box().value).toBe('draft for A')
  })

  it("a new-chat send from A that lands after the switch doesn't select A's chat in B", async () => {
    vi.mocked(listMessages).mockResolvedValue([])
    const send = deferred<SendResult>()
    vi.mocked(sendMessage).mockReturnValue(send.promise)
    const onChatCreated = vi.fn()

    const view = render(<ChatPane key="A" {...props} projectId="A" chatId={null} onChatCreated={onChatCreated} />)
    typeAndSend('question for A')
    expect(screen.getByText('Thinking')).toBeTruthy()
    view.rerender(<ChatPane key="B" {...props} projectId="B" chatId={null} onChatCreated={onChatCreated} />)
    expect(screen.queryByText('Thinking')).toBeNull()
    expect(box().disabled).toBe(false)

    await act(async () => send.resolve(result({ chatId: 'chatInA' })))
    expect(onChatCreated).not.toHaveBeenCalled()
  })
})

describe('ChatPane markdown', () => {
  it("renders no images from the model's reply, so it can't beacon to an outside URL", async () => {
    vi.mocked(listMessages).mockResolvedValue([msg(1, 'see ![chart](https://evil.example/?d=secret) here')])
    const view = render(<ChatPane {...props} chatId="A" />)
    await screen.findByText(/see/)
    expect(view.container.querySelector('img')).toBeNull()
  })
})

describe('ChatPane answers', () => {
  const web = 'Hello Interview › Support Agent › 2) The agent can take actions'
  const pdf = 'Designing Agents › Ch 3 › Tool use, p. 12'

  it('renders citations as chips named by their full path', async () => {
    vi.mocked(listMessages).mockResolvedValue([msg(1, `Act on orders [${web}](https://example.com/a) and [${pdf}].`)])
    render(<ChatPane {...props} chatId="A" />)
    const webChip = await screen.findByLabelText(web)
    expect(webChip.tagName).toBe('A')
    expect(webChip.getAttribute('href')).toBe('https://example.com/a')
    expect(webChip.textContent).toBe('2) The agent can take actions')
    // A PDF chip is a span: screen readers get its full path as visually hidden text, sighted users the short label.
    const pdfChip = screen.getByText(pdf).closest('[data-cite]')!
    expect(pdfChip.tagName).toBe('SPAN')
    expect(pdfChip.querySelector('[aria-hidden]')!.textContent).toBe('Tool use, p. 12')
  })

  it('shows a grade mark and drops the bold score from the reply', async () => {
    vi.mocked(listMessages).mockResolvedValue([msg(1, "**1/2 — Partial.** You're right that tools act.")])
    render(<ChatPane {...props} chatId="A" />)
    expect(await screen.findByText('Partial 1/2')).toBeTruthy()
    expect(screen.queryByText(/— Partial\./)).toBeNull()
    expect(screen.getByText(/You're right that tools act/)).toBeTruthy()
  })

  it('copies the raw markdown of a reply', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    vi.mocked(listMessages).mockResolvedValue([msg(1, `See [${pdf}].`)])
    render(<ChatPane {...props} chatId="A" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Copy answer' }))
    expect(writeText).toHaveBeenCalledWith(`See [${pdf}].`)
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeTruthy()
  })
})

describe('ChatPane new chat', () => {
  it('a starter fills the box without sending', () => {
    render(<ChatPane {...props} chatId={null} projectName="Agentic system design" />)
    expect(screen.getByRole('heading', { name: 'Ask about Agentic system design' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Quiz me on one idea' }))
    expect(box().value).toBe('Quiz me on one idea')
    expect(document.activeElement).toBe(box())
    expect(sendMessage).not.toHaveBeenCalled()
  })
})

const user = (ord: number, text: string): Message => ({ ord, role: 'user', text })
const result = (over: Partial<SendResult> = {}): SendResult =>
  ({ chatId: 'A', reply: 'r', mode: 'answer', suggestions: [], quizSection: null, learn: null, ...over })
const chips = () => screen.queryByRole('group', { name: 'Suggested follow-ups' })
const quiz = () => screen.queryByRole('group', { name: 'Quiz actions' })
const CHIPS: TurnState = { mode: 'answer', suggestions: ['Go deeper', 'Quiz me on this', 'Compare with caching', 'Fourth'] }
const QUIZ: TurnState = { mode: 'quiz_question', suggestions: ['ignored'], quizSection: 'Caching › Write policies' }

async function openChat(rows: Message[], state: TurnState, extra: Partial<ComponentProps<typeof ChatPane>> = {}) {
  vi.mocked(listMessages).mockResolvedValue(rows)
  vi.mocked(getTurnState).mockResolvedValue(state)
  render(<ChatPane {...props} chatId="A" {...extra} />)
  await screen.findByText(rows.at(-1)!.text)
  await act(async () => {})
}

describe('ChatPane follow-up chips', () => {
  it('shows up to 3 chips once, after the latest reply, loaded from the chat', async () => {
    await openChat([user(0, 'q1'), msg(1, 'first reply'), user(2, 'q2'), msg(3, 'latest reply')], CHIPS)
    expect(getTurnState).toHaveBeenCalledWith(sb, 'A')
    const group = chips()!
    expect([...group.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Go deeper', 'Quiz me on this', 'Compare with caching'])
    expect(screen.getAllByRole('group', { name: 'Suggested follow-ups' })).toHaveLength(1)
    const latest = screen.getByText('latest reply')
    expect(latest.compareDocumentPosition(group) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(quiz()).toBeNull()
  })

  it('hides while a turn is in flight', async () => {
    await openChat([msg(1, 'reply')], CHIPS)
    vi.mocked(sendMessage).mockReturnValue(deferred<SendResult>().promise)
    typeAndSend('another question')
    expect(chips()).toBeNull()
  })

  it('a chip sends its text at once, via chip, and keeps the draft', async () => {
    await openChat([msg(1, 'reply')], CHIPS)
    vi.mocked(sendMessage).mockReturnValue(deferred<SendResult>().promise)
    fireEvent.change(box(), { target: { value: 'half typed' } })
    fireEvent.click(screen.getByRole('button', { name: 'Go deeper' }))
    expect(sendMessage).toHaveBeenCalledWith(expect.objectContaining({ chatId: 'A', text: 'Go deeper', via: 'chip' }), expect.anything())
    expect(screen.getByText('Go deeper')).toBeTruthy()  // the user bubble
    expect(box().value).toBe('half typed')
  })

  it('takes the new turn state after a send', async () => {
    await openChat([msg(1, 'reply')], {})
    expect(chips()).toBeNull()
    vi.mocked(sendMessage).mockResolvedValue(result({ suggestions: ['Next idea'] }))
    vi.mocked(getTurnState).mockResolvedValue({ mode: 'answer', suggestions: ['Next idea'] })
    vi.mocked(listMessages).mockResolvedValue([msg(1, 'reply'), user(2, 'q'), msg(3, 'new reply')])
    typeAndSend('q')
    expect(await screen.findByRole('button', { name: 'Next idea' })).toBeTruthy()
  })

  it('ignores a malformed turn state', async () => {
    vi.mocked(listMessages).mockResolvedValue([msg(1, 'reply')])
    vi.mocked(getTurnState).mockImplementation(async () => parseTurnState({ mode: 'learn', suggestions: 'Go deeper' }))
    render(<ChatPane {...props} chatId="A" />)
    await screen.findByText('reply')
    await act(async () => {})
    expect(chips()).toBeNull()
    expect(quiz()).toBeNull()
  })

  it('a failed turn state read shows the chat without chips', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.mocked(listMessages).mockResolvedValue([msg(1, 'reply')])
    vi.mocked(getTurnState).mockRejectedValue(new Error('no column turn_state'))
    render(<ChatPane {...props} chatId="A" />)
    await screen.findByText('reply')
    await act(async () => {})
    expect(chips()).toBeNull()
    expect(screen.queryByRole('alert')).toBeNull()
    warn.mockRestore()
  })
})

describe('ChatPane quiz mode', () => {
  it('marks the open question, shows the quiz buttons instead of chips, and asks for an answer', async () => {
    await openChat([user(0, 'Quiz me'), msg(1, 'What does write-through cost?')], QUIZ)
    expect(chips()).toBeNull()
    expect([...quiz()!.querySelectorAll('button')].map((b) => b.textContent)).toEqual(["I don't know", 'Hint', 'End quiz'])
    expect(screen.getByText('Quiz')).toBeTruthy()
    expect(screen.getByTitle('Caching › Write policies').textContent).toBe('Caching › Write policies')
    expect(box().placeholder).toBe('Type your answer…')
  })

  it('a button sends its id via button, no text, and shows what the server will write', async () => {
    await openChat([msg(1, 'Question?')], QUIZ)
    vi.mocked(sendMessage).mockReturnValue(deferred<SendResult>().promise)
    fireEvent.click(screen.getByRole('button', { name: 'Hint' }))
    const input = vi.mocked(sendMessage).mock.calls[0][0]
    expect(input).toMatchObject({ chatId: 'A', via: 'button', button: 'hint' })
    expect(input.text).toBeUndefined()
    expect(screen.getByText('Give me a hint.')).toBeTruthy()
    expect(quiz()).toBeNull()
  })

  it('Hint is disabled, with a reason, once used', async () => {
    await openChat([msg(1, 'Question?')], { ...QUIZ, hintUsed: true })
    const hint = screen.getByRole('button', { name: 'Hint' })
    expect(hint.getAttribute('aria-disabled')).toBe('true')
    expect(hint.getAttribute('title')).toBe('Hint already used')
    fireEvent.click(hint)
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it("a refused button shows the server's line and re-reads the turn state, without touching the box", async () => {
    await openChat([msg(1, 'Question?')], QUIZ)
    vi.mocked(sendMessage).mockRejectedValue(new SendError('no quiz question is open', 'A'))
    vi.mocked(getTurnState).mockResolvedValue({ mode: 'answer', suggestions: [] })
    fireEvent.click(screen.getByRole('button', { name: 'End quiz' }))
    await act(async () => {})
    await act(async () => {})
    expect(screen.getByRole('alert').textContent).toMatch(/no quiz question is open/)
    expect(getTurnState).toHaveBeenCalledTimes(2)
    expect(quiz()).toBeNull()
    expect(box().value).toBe('')
    expect(screen.queryByText(/Not answered/)).toBeNull()
  })
})

describe('ChatPane starters', () => {
  it('an unedited starter is sent via starter, an edited one via typed', async () => {
    vi.mocked(listMessages).mockResolvedValue([])
    vi.mocked(sendMessage).mockReturnValue(deferred<SendResult>().promise)
    const view = render(<ChatPane {...props} projectId="A" chatId={null} />)
    fireEvent.click(screen.getByRole('button', { name: 'Quiz me on one idea' }))
    fireEvent.keyDown(box(), { key: 'Enter' })
    expect(vi.mocked(sendMessage).mock.calls[0][0]).toMatchObject({ text: 'Quiz me on one idea', via: 'starter' })

    view.rerender(<ChatPane {...props} projectId="B" chatId={null} />)
    fireEvent.click(screen.getByRole('button', { name: 'Quiz me on one idea' }))
    typeAndSend('Quiz me on one idea about caching')
    expect(vi.mocked(sendMessage).mock.calls[1][0]).toMatchObject({ via: 'typed' })
  })
})

describe('ChatPane quiz look after a hint', () => {
  it('stays on the question, not on the hint reply', async () => {
    await openChat([user(0, 'Quiz me'), msg(1, 'What does write-through cost?'), user(2, HINT_TEXT), msg(3, 'Hint: count the writes.')],
      { ...QUIZ, hintUsed: true })
    const label = screen.getByText('Quiz')
    const question = screen.getByText('What does write-through cost?')
    const hint = screen.getByText('Hint: count the writes.')
    const turnOf = (el: HTMLElement) => el.closest('[data-slot="message-content"]') ?? el.parentElement!.parentElement!
    expect(turnOf(question).contains(label)).toBe(true)
    expect(turnOf(hint).contains(label)).toBe(false)
  })

  it('stays on the stored question after a typed follow-up', async () => {
    await openChat([user(1, 'Quiz me'), msg(2, 'What does write-through cost?'), user(3, 'What is a write?'), msg(4, 'A write stores data.')],
      { ...QUIZ, questionOrd: 2 })
    const label = screen.getByText('Quiz')
    const turnOf = (el: HTMLElement) => el.closest('[data-slot="message-content"]') ?? el.parentElement!.parentElement!
    expect(turnOf(screen.getByText('What does write-through cost?')).contains(label)).toBe(true)
    expect(turnOf(screen.getByText('A write stores data.')).contains(label)).toBe(false)
  })
})

describe('ChatPane project starters', () => {
  it('shows the 3 general starters and the 2 project ones under "For this project"', () => {
    render(<ChatPane {...props} chatId={null} projectPrompts={['How do agents use tools?', 'What is a harness?', 'extra']} />)
    const own = screen.getByRole('group', { name: 'For this project' })
    expect([...own.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['How do agents use tools?', 'What is a harness?'])
    expect(screen.getAllByRole('button').filter((b) => b.closest('[role=group]') !== own)).toHaveLength(4)  // 3 + Send
  })
})

describe('ChatPane message limit', () => {
  const allowance = (used: number) => ({ used, max: 100, resets_on: '2027-01-01' })

  it('shows how many messages are left under the input', () => {
    render(<ChatPane {...props} chatId={null} allowance={allowance(13)} />)
    expect(screen.getByText('87 of 100 messages left this month')).toBeTruthy()
  })

  it('unlimited: keeps the input however many messages were used', () => {
    render(<ChatPane {...props} chatId={null} allowance={{ ...allowance(150), max: null }} />)
    expect(screen.getByText('Unlimited messages')).toBeTruthy()
    expect(box()).toBeTruthy()
  })

  it('at the limit, the message replaces the input and the starters, while the quiz buttons stay', async () => {
    await openChat([user(0, 'Quiz me'), msg(1, 'What does write-through cost?')], QUIZ, { allowance: allowance(100) })
    expect(screen.getByText("You've used all 100 messages this month. More on January 1.")).toBeTruthy()
    expect(screen.queryByLabelText('Message')).toBeNull()
    expect(quiz()).toBeTruthy()
  })

  it('a 429 from a send swaps the input for the message, with no error line', async () => {
    vi.mocked(listMessages).mockResolvedValue([])
    vi.mocked(sendMessage).mockRejectedValue(new SendError("You've used all 100 messages this month. More on January 1.", 'A',
      { limit: 'messages', used: 100, max: 100, resets_on: '2027-01-01' }))
    render(<ChatPane {...props} chatId="A" allowance={allowance(99)} />)
    typeAndSend('one more')
    expect(await screen.findByText("You've used all 100 messages this month. More on January 1.")).toBeTruthy()
    expect(screen.queryByLabelText('Message')).toBeNull()
    expect(screen.queryByText(/didn't answer/)).toBeNull()
  })
})
