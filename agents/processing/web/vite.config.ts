import { defineConfig } from 'vite'

// The dev server forwards /api to the ingest service, so the page and the API share one origin (no CORS).
export default defineConfig({
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
