import { useState } from 'react'
import { useLeaveWarning } from '../leave.ts'
import { SignedIn, type SignedInProps } from '../SignedIn.tsx'
import type { Draft } from './draft.ts'
import { Queue } from './Queue.tsx'

export function App(props: Omit<SignedInProps, 'children'>) {
  const [drafts, setDrafts] = useState<Record<string, Record<string, Draft>>>({})
  // Here, because a session can end while a note is open.
  useLeaveWarning(Object.values(drafts).some((ofUser) => Object.values(ofUser).some(({ note }) => note.trim())))
  return (
    <SignedIn {...props}>
      <Queue allDrafts={drafts} onDrafts={setDrafts} />
    </SignedIn>
  )
}
