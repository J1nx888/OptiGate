import { fileURLToPath, URL } from 'node:url';

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// The Flask dashboard serves the built SPA at /app/ (the internal planning notes, spa_host.py)
// and the JSON API at /api/v1/. In development, Vite serves the SPA and
// forwards everything that belongs to Flask to dashboard/dev_server.py
// (http://127.0.0.1:8787 by default). changeOrigin stays false so Flask sees
// Host: localhost:5173, which matches the browser's Origin header and passes
// the dashboard's cross-origin write check.
const FLASK_DEV = process.env.OG_FLASK_DEV_URL ?? 'http://127.0.0.1:8787';

export default defineConfig({
  base: '/app/',
  plugins: [react()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': { target: FLASK_DEV, changeOrigin: false },
      '/static': { target: FLASK_DEV, changeOrigin: false },
      '/ca-cert': { target: FLASK_DEV, changeOrigin: false },
      // The kid Watch app's API and OptiGate's copies of YouTube's player
      // scripts (dashboard/watch_page.py). The page itself is served by
      // Vite in development at /app/watch.html.
      '/watch/api': { target: FLASK_DEV, changeOrigin: false },
      '/watch/yt': { target: FLASK_DEV, changeOrigin: false },
      // The Kids Dashboard's API (dashboard/kids_page.py); its page is
      // /app/kids.html in development.
      '/kids/api': { target: FLASK_DEV, changeOrigin: false },
      '/kids/manifest.webmanifest': { target: FLASK_DEV, changeOrigin: false },
      '/kids/push-worker.js': { target: FLASK_DEV, changeOrigin: false },
    },
  },
  preview: { host: '127.0.0.1', port: 4173, strictPort: true },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // No source maps in the image: the dashboard is LAN-only and admin-only,
    // but there's no reason to ship them either.
    sourcemap: false,
    // Three pages: the admin SPA (index.html, served at /app/), the kid
    // Watch app (watch.html, served by Flask at /watch) and the Kids
    // Dashboard (kids.html, at /kids). Each gets only the chunks it imports.
    rolldownOptions: {
      input: {
        main: fileURLToPath(new URL('./index.html', import.meta.url)),
        watch: fileURLToPath(new URL('./watch.html', import.meta.url)),
        kids: fileURLToPath(new URL('./kids.html', import.meta.url)),
      },
    },
  },
});
