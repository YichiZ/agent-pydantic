import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { SITE_NAME } from './src/name.ts'

export default defineConfig({
  plugins: [react(), { name: 'site-name', transformIndexHtml: (html) => html.replaceAll('%SITE_NAME%', SITE_NAME) }],
  // Separate pages, so that the public one at the root loads none of the app's code.
  build: { rolldownOptions: { input: ['index.html', 'dashboard/index.html', 'queue/index.html', 'viewer/index.html'] } },
  // The local viewer's API server. It also serves the built pages, so that its URLs are relative everywhere.
  server: { proxy: { '/api': 'http://127.0.0.1:8010' } },
})
