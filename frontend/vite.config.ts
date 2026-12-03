import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Unique per build; the app compares it with dist/version.json to pick up new releases.
const BUILD_ID = (process.env.GITHUB_SHA || process.env.RENDER_GIT_COMMIT || '').slice(0, 12) || String(Date.now());

// In dev, /api is proxied to the FastAPI backend (see backend/README).
export default defineConfig({
  // relative asset paths: works at a domain root and under https://<user>.github.io/<repo>/
  base: './',
  define: { __BUILD_ID__: JSON.stringify(BUILD_ID) },
  plugins: [
    react(),
    {
      name: 'version-file',
      apply: 'build',
      generateBundle() {
        this.emitFile({ type: 'asset', fileName: 'version.json', source: JSON.stringify({ build: BUILD_ID }) });
      },
    },
  ],
  server: {
    host: true,
    port: 5173,
    proxy: { '/api': { target: process.env.VITE_API_PROXY ?? 'http://localhost:8000', changeOrigin: true } },
  },
  build: { target: 'es2020', sourcemap: false },
});
