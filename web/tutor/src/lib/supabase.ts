import { createClient } from '@supabase/supabase-js'

const url = import.meta.env.VITE_SUPABASE_URL as string | undefined
const anonKey = import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined

/** Whether this page load came from an invite link (`#…&type=invite`). Read before createClient, which strips the hash;
 * supabase-js has no event for it, only SIGNED_IN. */
export const invited = typeof window !== 'undefined' && /[#&]type=invite(&|$)/.test(window.location.hash)

/** Null when the env is missing; the app then shows one line instead of crashing. */
export const supabase = url && anonKey ? createClient(url, anonKey) : null
