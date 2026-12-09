import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  // Absolute asset paths: with client-side routing a refresh on /floors/12
  // would otherwise look for assets under /floors/assets/... and get a blank page.
  base: '/',
  server: {
    // Send /api to Express in development, so the browser sees ONE origin and
    // the httpOnly login cookie behaves exactly as it will in production.
    proxy: { '/api': 'http://localhost:3001' },
  },
  test: { environment: 'node' },
})
