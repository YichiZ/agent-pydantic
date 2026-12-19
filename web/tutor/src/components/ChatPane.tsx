import { useEffect, useRef, useState, type ComponentProps, type FormEvent, type KeyboardEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { ArrowUp } from 'lucide-react'
import Markdown from 'react-markdown'
import { Bubble, BubbleContent } from '@/components/ui/bubble'
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupTextarea } from '@/components/ui/input-group'
import { Message, MessageContent } from '@/components/ui/message'
import {
  MessageScroller, MessageScrollerButton, MessageScrollerContent, MessageScrollerItem,
  MessageScrollerProvider, MessageScrollerViewport,
} from '@/components/ui/message-scroller'
import { listMessages, type Message as ChatMessage } from '@/lib/chats'
import { prewarm, SendError, sendMessage } from '@/lib/send'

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
}

// Markdown without raw HTML (react-markdown escapes it by default) and without images, which would fetch a URL the
// model wrote with no click (a prompt-injected page could leak the chat that way); links open in a new tab.
const markdownClass = '[&_a]:underline [&_code]:font-mono [&_ol]:list-decimal [&_ol]:pl-5 [&_p:not(:first-child)]:mt-2 '
  + '[&_pre]:overflow-x-auto [&_ul]:list-disc [&_ul]:pl-5 [&_h1,&_h2,&_h3]:mt-3 [&_h1,&_h2,&_h3]:font-semibold'
const markdownComponents = {
  a: (props: ComponentProps<'a'>) => <a {...props} target="_blank" rel="noreferrer" />,
}

// Drafts and in-flight sends are kept per chat (a new chat per project), so switching chats mid-send neither shows
// nor loses another chat's.
type Pending = { text: string; waking: boolean }
const without = <T,>(rec: Record<string, T>, key: string) =>
  Object.fromEntries(Object.entries(rec).filter(([k]) => k !== key))

export function ChatPane({ sb, projectId, userId, chatId, onChatCreated, onTurnDone }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [pendings, setPendings] = useState<Record<string, Pending>>({})
  // A question whose send failed: shown in the conversation (it isn't in the saved history) until sent again.
  const [unanswered, setUnanswered] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const current = useRef<string | null | undefined>(chatId)  // undefined once unmounted: no late send lands here
  const handoff = useRef<string | null>(null)  // a new chat this pane just created: its send's error carries over

  useEffect(() => {
    current.current = chatId
    prewarm(sb)
    if (handoff.current !== chatId) setError('')
    handoff.current = null
    if (!chatId) return
    let live = true
    listMessages(sb, chatId)
      .then((rows) => { if (live) setMessages(rows) })
      .catch((e: Error) => { if (live) setError(e.message) })
    return () => { live = false }
  }, [sb, chatId])

  useEffect(() => () => { current.current = undefined }, [])

  const key = chatId ?? `new:${projectId}`
  const text = drafts[key] ?? ''
  const pending = pendings[key]
  const failedText = pending ? undefined : unanswered[key]
  const sending = pending !== undefined
  const shown = chatId ? messages : []
  const trimmed = text.trim()
  const tooLong = text.length > TEXT_MAX
  const setDraft = (k: string, value: string) => setDrafts((d) => ({ ...d, [k]: value }))

  /** Re-reads `id`'s messages; applies them only if the pane still shows `view` when the read lands. */
  async function reload(id: string, view: string | null) {
    try {
      const rows = await listMessages(sb, id)
      if (current.current === view) setMessages(rows)
    } catch (e) {
      if (current.current === view) setError((e as Error).message)
    }
  }

  async function send(e?: FormEvent) {
    e?.preventDefault()
    if (sending || !trimmed || tooLong) return
    const sentFrom = chatId
    const sentKey = key
    setPendings((p) => ({ ...p, [sentKey]: { text, waking: false } }))
    setDraft(sentKey, '')
    setUnanswered((u) => without(u, sentKey))
    setError('')
    const onWaking = () => setPendings((p) => (p[sentKey] ? { ...p, [sentKey]: { ...p[sentKey], waking: true } } : p))
    let landed: string | null = sentFrom
    let failed = false
    try {
      landed = (await sendMessage({ chatId, projectId, userId, text }, { sb, onWaking })).chatId
    } catch (err) {
      failed = true
      if (err instanceof SendError) landed = err.chatId
      if (current.current === sentFrom) setError(`The tutor didn't answer: ${(err as Error).message}, try again`)
    }
    const stayed = current.current === sentFrom
    // A failed first send that created a chat moves to it (if the user stayed), so its draft goes there too.
    if (failed) {
      const failedKey = stayed && !sentFrom && landed ? landed : sentKey
      setDraft(failedKey, text)
      setUnanswered((u) => ({ ...u, [failedKey]: text }))
    }
    // The server's history is the truth: re-read it if the user is still on this chat.
    if (landed && stayed) {
      await reload(landed, sentFrom)
      if (!sentFrom && current.current === sentFrom) {
        handoff.current = landed
        onChatCreated(landed)
      }
    }
    if (landed) onTurnDone()
    setPendings((p) => without(p, sentKey))
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      void send()
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <MessageScrollerProvider autoScroll>
        <MessageScroller className="flex-1">
          <MessageScrollerViewport>
            <MessageScrollerContent className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
              {shown.length === 0 && !sending && failedText === undefined && (
                <p className="py-12 text-center text-muted-foreground">
                  {chatId ? 'No messages yet.' : 'Ask a question to start a new chat.'}
                </p>
              )}
              {shown.map((m) => <Turn key={m.ord} id={String(m.ord)} role={m.role} text={m.text} />)}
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
                    <Message>
                      <MessageContent>
                        <Bubble variant="muted">
                          <BubbleContent className="text-muted-foreground" aria-live="polite">
                            {pending.waking ? 'Waking up the tutor…' : 'Thinking…'}
                          </BubbleContent>
                        </Bubble>
                      </MessageContent>
                    </Message>
                  </MessageScrollerItem>
                </>
              )}
            </MessageScrollerContent>
          </MessageScrollerViewport>
          <MessageScrollerButton />
        </MessageScroller>
      </MessageScrollerProvider>

      <form onSubmit={send} className="mx-auto w-full max-w-3xl p-4 pt-0">
        <InputGroup>
          <InputGroupTextarea aria-label="Message" placeholder="Ask the tutor…" value={text} disabled={sending}
            onChange={(e) => setDraft(key, e.target.value)} onKeyDown={onKeyDown} className="max-h-48" />
          <InputGroupAddon align="block-end" className="justify-end">
            <InputGroupButton type="submit" size="icon-sm" variant="default" aria-label="Send"
              disabled={sending || !trimmed || tooLong}><ArrowUp /></InputGroupButton>
          </InputGroupAddon>
        </InputGroup>
        {tooLong && <p role="alert" className="mt-2 text-sm text-destructive">
          Messages are limited to {TEXT_MAX} characters (this one has {text.length}).</p>}
        {!tooLong && error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}
      </form>
    </div>
  )
}

function Turn({ id, role, text }: { id: string; role: ChatMessage['role']; text: string }) {
  const mine = role === 'user'
  return (
    <MessageScrollerItem messageId={id} scrollAnchor={mine}>
      <Message align={mine ? 'end' : 'start'}>
        <MessageContent>
          <Bubble align={mine ? 'end' : 'start'} variant={mine ? 'muted' : 'ghost'}>
            <BubbleContent className={mine ? 'whitespace-pre-wrap' : markdownClass}>
              {mine ? text : <Markdown components={markdownComponents} disallowedElements={['img']}>{text}</Markdown>}
            </BubbleContent>
          </Bubble>
        </MessageContent>
      </Message>
    </MessageScrollerItem>
  )
}
