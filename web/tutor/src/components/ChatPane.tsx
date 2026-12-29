import {
  isValidElement, useEffect, useRef, useState, type ComponentProps, type FormEvent, type KeyboardEvent, type ReactNode,
} from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { ArrowUp, Check, Copy } from 'lucide-react'
import Markdown from 'react-markdown'
import { Bubble, BubbleContent } from '@/components/ui/bubble'
import { Button } from '@/components/ui/button'
import { InputGroupTextarea } from '@/components/ui/input-group'
import { Message, MessageContent } from '@/components/ui/message'
import {
  MessageScroller, MessageScrollerButton, MessageScrollerContent, MessageScrollerItem,
  MessageScrollerProvider, MessageScrollerViewport,
} from '@/components/ui/message-scroller'
import { QuizLabel, TurnActions, type Outgoing } from '@/components/TurnActions'
import { SupportLink } from '@/components/SupportLink'
import { WorkedExample } from '@/components/WorkedExample'
import {
  getTurnState, listMessages, quizQuestionOrd, type Message as ChatMessage, type TurnState,
} from '@/lib/chats'
import { left, limitMessage, messagesLeft, type Allowance, type LimitHit } from '@/lib/limits'
import { prewarm, SendError, sendMessage } from '@/lib/send'
import { CITE_HREF, citeLabel, isCitation, linkBareCitations, parseGrade, type Grade } from '@/lib/answer'
import { parseExample } from '@/lib/example'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

const TEXT_MAX = 4000

type Props = {
  sb: SupabaseClient
  projectId: string
  userId: string
  chatId: string | null
  /** A send created a chat: select it. */
  onChatCreated: (id: string) => void
  /** A send finished (or created a chat): the chat list's order or contents changed. */
  onTurnDone: () => void
  /** Named in the new-chat empty state. */
  projectName?: string
  /** The project's own starter prompts, under "For this project" (design doc §3.6.1). */
  projectPrompts?: string[]
  /** The monthly message allowance, shown under the input; none left replaces the input (§3.5). */
  allowance?: Allowance | null
  /** For the Contact the founder link on the limit message. */
  email?: string
  /** A reply arrived (not a failure): the minimized docked chat shows a dot. */
  onReply?: () => void
  /** Learn (§3.7): the buttons under the latest reply, in place of chips and quiz buttons. */
  actions?: (send: (out: Outgoing) => void) => ReactNode
  /** Learn: shown in place of the input when set (the mastered note). */
  instead?: (send: (out: Outgoing) => void) => ReactNode
  /** Learn: above the input (the one-line skill map on phones). */
  aboveInput?: ReactNode
  placeholder?: string
}

// Markdown without raw HTML (react-markdown escapes it by default) and without images, which would fetch a URL the
// model wrote with no click (a prompt-injected page could leak the chat that way); links open in a new tab.
const markdownClass = '[&_a:not([data-cite])]:underline [&_code]:font-mono [&_ol]:list-decimal [&_ol]:pl-5 [&_p:not(:first-child)]:mt-2 '
  + '[&_pre]:overflow-x-auto [&_ul]:list-disc [&_ul]:pl-5 [&_:is(ul,ol)]:my-2 [&_li]:mt-1.5 [&_li]:pl-0.5 '
  + '[&_:is(h1,h2,h3)]:mt-4 [&_:is(h1,h2,h3)]:mb-1 [&_:is(h1,h2,h3)]:font-serif [&_:is(h1,h2,h3)]:text-[1.15em] '
  + '[&_:is(h1,h2,h3)]:font-medium [&_:is(h1,h2,h3):first-child]:mt-0 [&_strong]:font-semibold'
const markdownComponents = {
  // Learn's worked examples arrive as ```example blocks; any other code block stays one.
  pre: ({ children }: ComponentProps<'pre'>) => {
    const code = isValidElement<{ className?: string; children?: ReactNode }>(children) ? children.props : null
    if (code?.className !== 'language-example') return <pre>{children}</pre>
    const text = textOf(code.children), example = parseExample(text)
    return example ? <WorkedExample example={example} md={(t) => <AnswerMarkdown text={t} />} />
      : <p className="whitespace-pre-line">{text.trim()}</p>
  },
  a: (props: ComponentProps<'a'>) => {
    const full = textOf(props.children)
    if (!isCitation(full)) return <a {...props} target="_blank" rel="noreferrer" />
    const label = citeLabel(full)
    // The section truncates; the page never does, since it's what the reader looks up.
    const [, section = label, page = ''] = /^(.*?)(, pp?\. .+)?$/.exec(label) ?? []
    const inner = <><span className="min-w-0 truncate">{section}</span>{page && <span className="shrink-0">{page}</span>}</>
    if (props.href === CITE_HREF) return <span data-cite className={CHIP} title={full}>
      <span aria-hidden="true" className="contents">{inner}</span><span className="sr-only">{full}</span></span>
    return <a data-cite href={props.href} target="_blank" rel="noreferrer" title={full} aria-label={full}
      className={cn(CHIP, 'transition-colors hover:bg-highlighter/60', FOCUS)}>{inner}</a>
  },
}

// A citation: a highlighter chip with the section (and page); the full path is in its title and accessible name.
const CHIP = 'mx-px inline-flex max-w-[34ch] whitespace-nowrap rounded-[4px] bg-highlighter/35 px-1.5 align-text-bottom '
  + 'text-[0.8em] leading-normal font-medium text-ink no-underline'

function textOf(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  return ''
}

const STARTERS = ['Quiz me on one idea', 'Summarize the key ideas, with sources', 'Explain the hardest idea simply']
const SLOW_MS = 20_000

/** A chat without a readable turn state still works, just without chips or quiz buttons. */
function loadTurnState(sb: SupabaseClient, id: string): Promise<TurnState> {
  return getTurnState(sb, id).catch((e: Error) => {
    console.warn('Turn state not loaded', e)
    return {}
  })
}

/** Focus the box on mouse/trackpad devices only: on a phone it would pop the keyboard up unasked. */
function focusOnFinePointer(el: HTMLTextAreaElement | null) {
  if (window.matchMedia?.('(pointer: fine)').matches) el?.focus()
}

// Drafts and in-flight sends are kept per chat (a new chat per project), so switching chats mid-send neither shows
// nor loses another chat's.
type Pending = { text: string; waking: boolean; since: number }
const without = <T,>(rec: Record<string, T>, key: string) =>
  Object.fromEntries(Object.entries(rec).filter(([k]) => k !== key))

export function ChatPane({
  sb, projectId, userId, chatId, onChatCreated, onTurnDone, projectName, projectPrompts, allowance, email = '', onReply,
  actions, instead, aboveInput, placeholder,
}: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [pendings, setPendings] = useState<Record<string, Pending>>({})
  // A question whose send failed: shown in the conversation (it isn't in the saved history) until sent again.
  const [unanswered, setUnanswered] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const current = useRef<string | null | undefined>(chatId)  // undefined once unmounted: no late send lands here
  const handoff = useRef<string | null>(null)  // a new chat this pane just created: its send's error carries over
  const box = useRef<HTMLTextAreaElement>(null)
  // The reply that just arrived after a send (not history): it fades in.
  const [fresh, setFresh] = useState<number | null>(null)
  // What each chat's latest reply offers (chips, an open quiz question).
  const [turnStates, setTurnStates] = useState<Record<string, TurnState>>({})
  const setTurnState = (id: string, t: TurnState) => setTurnStates((all) => ({ ...all, [id]: t }))
  const picked = useRef<Record<string, string>>({})  // the starter put in each box, to tell it from typed text
  const [limitHit, setLimitHit] = useState<LimitHit | null>(null)  // a send was refused by the message limit

  useEffect(() => {
    current.current = chatId
    prewarm(sb)
    if (handoff.current !== chatId) { setError(''); setFresh(null) }
    handoff.current = null
    if (!chatId) return
    let live = true
    listMessages(sb, chatId)
      .then((rows) => { if (live) setMessages(rows) })
      .catch((e: Error) => { if (live) setError(e.message) })
    void loadTurnState(sb, chatId).then((t) => setTurnStates((all) => ({ ...all, [chatId]: t })))
    return () => { live = false }
  }, [sb, chatId])

  useEffect(() => () => { current.current = undefined }, [])

  const key = chatId ?? `new:${projectId}`
  useEffect(() => focusOnFinePointer(box.current), [key])

  const text = drafts[key] ?? ''
  const pending = pendings[key]
  const failedText = pending ? undefined : unanswered[key]
  const sending = pending !== undefined
  const shown = chatId ? messages : []
  const trimmed = text.trim()
  const tooLong = text.length > TEXT_MAX
  const setDraft = (k: string, value: string) => setDrafts((d) => ({ ...d, [k]: value }))
  const latestReply = shown.at(-1)?.role === 'assistant' ? shown.at(-1)!.ord : null
  const turnState = (chatId && turnStates[chatId]) || {}
  const quizOpen = turnState.mode === 'quiz_question'
  const quizOrd = quizOpen ? quizQuestionOrd(shown, turnState.questionOrd) : null
  // Out of messages: the input goes, starters and chips hide; quiz buttons are free, so they stay (§3.5).
  // Never for unlimited: left is Infinity.
  const used = limitHit ?? (allowance && left(allowance) === 0 && allowance.resets_on
    ? { limit: 'messages', used: allowance.used, max: allowance.max ?? 0, resets_on: allowance.resets_on } : null)

  /** Re-reads `id`'s messages; applies them only if the pane still shows `view` when the read lands. `answered`:
   * the last message is the reply that was just sent for, so it fades in. */
  async function reload(id: string, view: string | null, answered: boolean) {
    try {
      const [rows, turn] = await Promise.all([listMessages(sb, id), loadTurnState(sb, id)])
      if (current.current !== view) return
      setMessages(rows)
      setTurnState(id, turn)
      const last = rows.at(-1)
      if (answered && last?.role === 'assistant') setFresh(last.ord)
      // Back to the box, unless the user has moved focus somewhere on purpose while waiting.
      const active = document.activeElement
      if (!active || active === document.body || active === box.current) focusOnFinePointer(box.current)
    } catch (e) {
      if (current.current === view) setError((e as Error).message)
    }
  }

  function send(e?: FormEvent) {
    e?.preventDefault()
    if (sending || !trimmed || tooLong) return
    const via = picked.current[key] === text ? 'starter' : 'typed'
    picked.current = without(picked.current, key)
    setDraft(key, '')
    void sendTurn({ text, via })
  }

  /** Sends a typed message, a chip or a quiz button. A button sends no text, so a failed one restores nothing. */
  async function sendTurn(out: Outgoing) {
    if (sending) return
    const { text } = out
    const sentFrom = chatId
    const sentKey = key
    setPendings((p) => ({ ...p, [sentKey]: { text, waking: false, since: Date.now() } }))
    setUnanswered((u) => without(u, sentKey))
    setError('')
    const onWaking = () => setPendings((p) => (p[sentKey] ? { ...p, [sentKey]: { ...p[sentKey], waking: true } } : p))
    let landed: string | null = sentFrom
    let failed = false
    try {
      const input = out.button ? { button: out.button, via: out.via } : { text, via: out.via }
      landed = (await sendMessage({ chatId, projectId, userId, ...input },
        { sb, onWaking, onCreated: () => onTurnDone() })).chatId
    } catch (err) {
      failed = true
      if (err instanceof SendError) landed = err.chatId
      if (err instanceof SendError && err.limit) setLimitHit(err.limit)
      else if (current.current === sentFrom) setError(`The tutor didn't answer: ${(err as Error).message}, try again`)
    }
    const stayed = current.current === sentFrom
    // A failed first send that created a chat moves to it (if the user stayed), so its draft goes there too.
    if (failed && !out.button) {
      const failedKey = stayed && !sentFrom && landed ? landed : sentKey
      // Restore the question only into an empty box: the user may have started typing the next one meanwhile.
      setDrafts((d) => (d[failedKey] ? d : { ...d, [failedKey]: text }))
      setUnanswered((u) => ({ ...u, [failedKey]: text }))
    }
    // The server's history and turn state are the truth: re-read them if the user is still on this chat.
    if (landed && stayed) {
      await reload(landed, sentFrom, !failed)
      if (!sentFrom && current.current === sentFrom) {
        handoff.current = landed
        onChatCreated(landed)
      }
    }
    if (landed) onTurnDone()
    if (!failed) onReply?.()
    setPendings((p) => without(p, sentKey))
  }

  const sendOut = (out: Outgoing) => void sendTurn(out)

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      send()
    }
  }

  return (
    <div className="@container flex min-h-0 flex-1 flex-col">
      <MessageScrollerProvider autoScroll>
        <MessageScroller className="flex-1">
          <MessageScrollerViewport>
            <MessageScrollerContent className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
              {shown.length === 0 && !sending && failedText === undefined && (chatId
                ? <p className="py-12 text-center text-muted-foreground">No messages yet.</p>
                : <Welcome projectName={projectName} prompts={used ? null : projectPrompts ?? []} onPick={(s) => {
                  setDraft(key, s)
                  picked.current = { ...picked.current, [key]: s }
                  box.current?.focus()
                }} />)}
              {shown.map((m, i) => (
                <Turn key={m.ord} id={String(m.ord)} role={m.role} text={m.text} fresh={m.ord === fresh}
                  quiz={m.ord === quizOrd ? turnState.quizSection ?? '' : undefined}
                  copy={m.role === 'assistant' && shown[i + 1]?.role !== 'assistant' ? replyRun(shown, i) : undefined} />
              ))}
              {latestReply !== null && !sending && (
                <MessageScrollerItem messageId="turn-actions">
                  {actions ? actions(sendOut)
                    : <TurnActions state={used && !quizOpen ? {} : turnState} onSend={sendOut} />}
                </MessageScrollerItem>
              )}
              {failedText !== undefined && (
                <>
                  <Turn id="unanswered" role="user" text={failedText} />
                  <p className="text-right text-xs text-muted-foreground">Not answered. It's still in the box below.</p>
                </>
              )}
              {pending && (
                <>
                  <Turn id="pending-user" role="user" text={pending.text} />
                  <MessageScrollerItem messageId="pending-reply">
                    <PendingReply waking={pending.waking} since={pending.since} />
                  </MessageScrollerItem>
                </>
              )}
            </MessageScrollerContent>
          </MessageScrollerViewport>
          <MessageScrollerButton />
        </MessageScroller>
      </MessageScrollerProvider>

      {aboveInput}
      {instead?.(sendOut) || (used ? <LimitReached hit={used} email={email} quiz={quizOpen} /> : <form onSubmit={send} className="mx-auto w-full max-w-3xl p-4 pt-0">
        {/* Never disabled while sending (that would drop focus): only the submit is blocked. */}
        <div className={cn('flex items-end gap-2 rounded-2xl border border-input bg-card py-1.5 pr-1.5 pl-2',
          'shadow-[0_1px_2px_rgb(24_34_43/0.05),0_6px_20px_-12px_rgb(24_34_43/0.18)] transition-[border-color,box-shadow]',
          'focus-within:border-pine/50 focus-within:ring-3 focus-within:ring-pine/12')}>
          <InputGroupTextarea ref={box} aria-label="Message" placeholder={placeholder ?? (quizOpen ? 'Type your answer…' : 'Ask the tutor…')} value={text} rows={1}
            onChange={(e) => setDraft(key, e.target.value)} onKeyDown={onKeyDown}
            className="min-h-9 max-h-48 py-1.5 text-[15px] leading-6 md:text-[15px]" />
          <Button type="submit" size="icon-sm" aria-label="Send" className="mb-px rounded-full"
            disabled={sending || !trimmed || tooLong}><ArrowUp /></Button>
        </div>
        <p className="mt-1.5 flex justify-between gap-3 px-2 text-xs text-graphite">
          <span className="hidden @lg:inline">Enter to send, Shift+Enter for a new line</span>
          {allowance && <span className="ml-auto tabular-nums">{messagesLeft(allowance)}</span>}
        </p>
        {tooLong && <p role="alert" className="mt-2 text-sm text-destructive">
          Messages are limited to {TEXT_MAX} characters (this one has {text.length}).</p>}
        {!tooLong && error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}
      </form>)}
    </div>
  )
}

/** The tutor can answer one question in several messages: the whole run ending at `end`, for one Copy button. */
function replyRun(rows: ChatMessage[], end: number): string {
  let start = end
  while (start > 0 && rows[start - 1].role === 'assistant') start--
  return rows.slice(start, end + 1).map((m) => m.text).join('\n\n')
}

/** `copy`: set on the last message of a reply, with the text the Copy button copies. `quiz`: the open quiz
 * question's section ('' if unknown), which gives it the quiz look. */
type TurnProps = { id: string; role: ChatMessage['role']; text: string; fresh?: boolean; copy?: string; quiz?: string }

/** The tutor's markdown, its citations drawn as chips. */
export function AnswerMarkdown({ text }: { text: string }) {
  return <Markdown components={markdownComponents} disallowedElements={['img']}>{linkBareCitations(text)}</Markdown>
}

function Turn({ id, role, text, fresh, copy, quiz }: TurnProps) {
  const mine = role === 'user'
  const { score, body } = mine ? { score: null, body: text } : parseGrade(text)
  return (
    <MessageScrollerItem messageId={id} scrollAnchor={mine}>
      <Message align={mine ? 'end' : 'start'}
        className={cn(fresh && 'animate-in fade-in-0 slide-in-from-bottom-1.5 duration-[220ms] ease-out')}>
        <MessageContent className={cn(quiz !== undefined && 'gap-1.5 border-l-2 border-pine pl-3.5')}>
          {quiz !== undefined && <QuizLabel section={quiz} />}
          {score !== null && <GradeMark score={score} />}
          <Bubble align={mine ? 'end' : 'start'} variant={mine ? 'muted' : 'ghost'}>
            <BubbleContent className={mine ? 'whitespace-pre-wrap' : markdownClass}>
              {mine ? text : <AnswerMarkdown text={body} />}
            </BubbleContent>
          </Bubble>
          {copy !== undefined && <CopyAnswer text={copy} />}
        </MessageContent>
      </Message>
    </MessageScrollerItem>
  )
}

const GRADES: Record<Grade, { label: string; className: string }> = {
  2: { label: 'Got it', className: 'border-pine/35 bg-pine/[0.06] text-pine' },
  1: { label: 'Partial', className: 'border-graphite/40 text-ink' },
  0: { label: 'Missed', className: 'border-red-pencil/40 bg-red-pencil/[0.06] text-red-pencil' },
}

function GradeMark({ score }: { score: Grade }) {
  const { label, className } = GRADES[score]
  return (
    <p className={cn('w-fit rounded-full border px-2 py-px text-xs font-medium tabular-nums', className)}>
      {`${label} ${score}/2`}
    </p>
  )
}

function CopyAnswer({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const t = setTimeout(() => setCopied(false), 1500)
    return () => clearTimeout(t)
  }, [copied])
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch (e) {
      console.warn('Copy failed', e)  // no clipboard permission: the button just doesn't flip to "Copied"
    }
  }
  return (
    <Button type="button" variant="ghost" size="icon-xs" onClick={copy} aria-label={copied ? 'Copied' : 'Copy answer'}
      className={cn('-mt-1 text-graphite opacity-0 transition-opacity group-hover/message:opacity-100',
        'group-focus-within/message:opacity-100 [@media(hover:none)]:opacity-100')}>
      {copied ? <Check /> : <Copy />}
    </Button>
  )
}

/** The reply in flight: three pulsing dots and a label that only changes when there's news (waking, slow). */
function PendingReply({ waking, since }: { waking: boolean; since: number }) {
  const [slow, setSlow] = useState(() => Date.now() - since >= SLOW_MS)
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), Math.max(0, since + SLOW_MS - Date.now()))
    return () => clearTimeout(t)
  }, [since])
  const label = waking ? 'Waking the tutor. The first answer after a break can take up to a minute.'
    : slow ? 'Still working. Some answers take up to a minute.' : 'Thinking'
  return (
    <div className="flex items-center gap-2.5 py-1 text-sm text-graphite">
      <span aria-hidden="true" className="flex gap-1">
        {[0, 1, 2].map((i) => (
          <span key={i} className="tutor-dot size-1.5 rounded-full bg-pine" style={{ animationDelay: `${i * 160}ms` }} />
        ))}
      </span>
      <span aria-live="polite">{label}</span>
    </div>
  )
}

/** In place of the input once the month's messages are used up (design doc §3.5, §4.5.1 rule 5). */
function LimitReached({ hit, email, quiz }: { hit: LimitHit; email: string; quiz: boolean }) {
  return (
    <div role="status" className="mx-auto w-full max-w-3xl p-4 pt-0">
      <div className="rounded-2xl border border-dashed border-input px-4 py-3.5">
        <p className="text-[15px] text-ink">{limitMessage(hit)}</p>
        <p className="mt-1 flex flex-wrap items-baseline gap-x-3 text-sm text-graphite">
          {quiz && <span>The quiz buttons above still work.</span>}
          <SupportLink subject="Tutor: message limit" email={email} />
        </p>
      </div>
    </div>
  )
}

const STARTER_BUTTON = cn('max-w-full rounded-full border border-border bg-card px-3.5 py-1.5 text-left text-sm text-ink',
  'transition-colors hover:border-pine/40 hover:bg-accent', FOCUS)

/** `prompts`: the project's own starters; null hides every starter (no messages left). */
function Welcome({ projectName, prompts, onPick }: {
  projectName?: string; prompts: string[] | null; onPick: (starter: string) => void
}) {
  const own = (prompts ?? []).slice(0, 2)
  return (
    <div className="flex min-h-[50dvh] flex-col justify-center py-8">
      <h2 className="font-serif text-[1.75rem] leading-tight font-medium text-ink sm:text-[2rem]">
        {projectName ? `Ask about ${projectName}` : 'Ask the tutor'}
      </h2>
      <p className="mt-2 text-sm text-graphite">
        Answers cite the page they come from. Ask for a quiz whenever you're ready.
      </p>
      {prompts && <div className="mt-6 flex flex-col items-start gap-2">
        {STARTERS.map((s) => <button key={s} type="button" onClick={() => onPick(s)} className={STARTER_BUTTON}>{s}</button>)}
      </div>}
      {own.length > 0 && (
        <div role="group" aria-labelledby="project-starters" className="mt-5 flex flex-col items-start gap-2">
          <p id="project-starters" className="text-xs font-medium text-graphite">For this project</p>
          {own.map((s) => <button key={s} type="button" onClick={() => onPick(s)} className={STARTER_BUTTON}>{s}</button>)}
        </div>
      )}
    </div>
  )
}
