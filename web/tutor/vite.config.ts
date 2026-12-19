import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { configDefaults, defineConfig } from 'vitest/config'

// Local run (off by default): start with VITE_SUPABASE_URL=http://localhost:5173, TUTOR_SUPABASE=<project URL> and
// TUTOR_LOCAL_FUNCTIONS=<local Edge Function server>. Auth and REST are proxied to the real project, /functions/v1/*
// to the local functions.
const { TUTOR_SUPABASE: supabase, TUTOR_LOCAL_FUNCTIONS: functions } = process.env

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  server:
    supabase && functions
      ? {
          proxy: {
            '/functions/v1': { target: functions, changeOrigin: true },
            '^/(auth|rest)/v1': { target: supabase, changeOrigin: true },
          },
        }
      : undefined,
  // e2e/ holds Playwright specs (npm run test:e2e).
  test: { exclude: [...configDefaults.exclude, 'e2e/**'] },
})
