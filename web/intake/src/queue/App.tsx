import { useState } from 'react'
import { SignedIn, type SignedInProps } from '../SignedIn.tsx'
import type { Draft } from './draft.ts'
import { Queue } from './Queue.tsx'

export function App(props: Omit<SignedInProps, 'children'>) {
  const [drafts, setDrafts] = useState<Record<string, Record<string, Draft>>>({})
  return (
    <SignedIn {...props}>
      <Queue allDrafts={drafts} onDrafts={setDrafts} />
    </SignedIn>
  )
}
