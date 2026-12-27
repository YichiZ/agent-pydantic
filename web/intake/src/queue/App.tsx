import { useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import type { Link } from '../link.ts'
import { SignedIn } from '../SignedIn.tsx'
import type { Draft } from './draft.ts'
import { Queue } from './Queue.tsx'

export function App({ sb, link }: { sb: SupabaseClient | null; link: Link | null }) {
  const [drafts, setDrafts] = useState<Record<string, Record<string, Draft>>>({})
  return (
    <SignedIn sb={sb} link={link}>
      <Queue allDrafts={drafts} onDrafts={setDrafts} />
    </SignedIn>
  )
}
