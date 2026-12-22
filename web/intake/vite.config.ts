import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  // The intake API server. In production it also serves the built page, so URLs are relative everywhere.
  server: { proxy: { '/api': 'http://127.0.0.1:8010' } },
})
