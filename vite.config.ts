import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const allowedHosts = ['localhost', '127.0.0.1', '.trycloudflare.com'];

export default defineConfig({
  // The app is served from the domain root (GitHub Pages custom domain).
  base: '/',
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: { allowedHosts },
  preview: { allowedHosts },
});
