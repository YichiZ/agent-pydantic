import { defineConfig, devices } from '@playwright/test'

/** Fake Supabase origin: nothing listens here, every call is answered by e2e/fake-supabase.ts. */
export const SUPABASE_URL = 'http://127.0.0.1:54399'
const PORT = 5199

export default defineConfig({
  testDir: 'e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? 'github' : 'list',
  use: { baseURL: `http://localhost:${PORT}`, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: `npm run dev -- --port ${PORT} --strictPort --bypass-lock`,
    url: `http://localhost:${PORT}`,
    reuseExistingServer: !process.env.CI,
    // --bypass-lock: a dev server on 5173 (the preview) may already be running for this folder.
    // Shell env outranks .env.local in Vite, so the real project is never contacted.
    env: { VITE_SUPABASE_URL: SUPABASE_URL, VITE_SUPABASE_ANON_KEY: 'e2e' },
  },
})
