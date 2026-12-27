/** What this site was built with. The public page loads this file, so nothing here may import the app. */
/** The hosted API, without a slash at the end. */
export const apiUrl = (): string | null => import.meta.env.VITE_API_URL?.replace(/\/+$/, '') || null

/** Built for `python -m agents.intake serve`: only the viewer, on this machine, without accounts. */
export const isLocal = (): boolean => !import.meta.env.VITE_SUPABASE_URL && !import.meta.env.VITE_SUPABASE_ANON_KEY && !apiUrl()

/** Where supabase-js keeps the session in localStorage, so that the public page can see that there is one. */
export const SESSION_KEY = 'intake.session'
