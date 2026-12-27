import { createContext, useContext } from 'react'
import type { StaffApi } from './staffApi.ts'

export type StaffSession = {
  userId: string
  /** Sends requests with this user's token, whichever it is by then. */
  api: StaffApi
  /** Said once, after a new password was saved. */
  welcome: string
  signOut: () => void
}

export const SessionContext = createContext<StaffSession | null>(null)

/** Who is signed in. Null only in the local viewer, which has no accounts. */
export const useSession = () => useContext(SessionContext)

/** For what is only ever shown inside `SignedIn`. */
export function useStaff(): StaffSession {
  const session = useSession()
  if (!session) throw new Error('This page needs SignedIn around it.')
  return session
}
