import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

// Unique per build; the app compares it with dist/version.json to pick up new releases.
const BUILD_ID = (process.env.GITHUB_SHA || process.env.RENDER_GIT_COMMIT || '').slice(0, 12) || String(Date.now());

// In dev, /api is proxied to the FastAPI backend (see backend/README).
const here = (p: string) => fileURLToPath(new URL(p, import.meta.url));

// `vite build --mode demo` produces an offline preview: in-memory API and a stub Telegram object.
const demo = () => ({
  name: 'demo',
  enforce: 'pre' as const,
  resolveId(source: string, importer?: string) {
    if (!importer || importer.includes('/src/demo/') || !/client$/.test(source)) return null;
    const target = fileURLToPath(new URL(source + '.ts', 'file://' + importer));
    if (target === here('./src/api/client.ts')) return here('./src/demo/client.ts');
    return null;
  },
  transformIndexHtml(html: string) {
    const mock = readFileSync(here('./src/demo/telegram-mock.js'), 'utf8');
    return html.replace(/<script src="https:\/\/telegram\.org[^>]*><\/script>/, `<script>${mock}</script>`);
  },
});

export default defineConfig(({ mode }) => ({
  // relative asset paths: works at a domain root and under https://<user>.github.io/<repo>/
  base: './',
  define: { __BUILD_ID__: JSON.stringify(BUILD_ID) },
  plugins: [
    react(),
    mode === 'demo' && demo(),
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
}));
