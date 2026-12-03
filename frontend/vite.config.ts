import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// In dev, /api is proxied to the FastAPI backend (see backend/README).
export default defineConfig({
  // relative asset paths: works at a domain root and under https://<user>.github.io/<repo>/
  base: './',
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: { '/api': { target: process.env.VITE_API_PROXY ?? 'http://localhost:8000', changeOrigin: true } },
  },
  build: { target: 'es2020', sourcemap: false },
});
