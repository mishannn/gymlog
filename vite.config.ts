import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const allowedHosts = ['localhost', '127.0.0.1', '.trycloudflare.com'];

export default defineConfig(({ mode }) => ({
  // GitHub Pages serves project sites from /<repo>/, so production assets
  // need that prefix. Dev stays at the root for convenience.
  base: mode === 'production' ? '/gymlog/' : '/',
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: { allowedHosts },
  preview: { allowedHosts },
}));
