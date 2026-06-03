import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const devPort = Number(process.env.VITE_DEV_PORT || 5173)
const apiTarget = process.env.VITE_API_TARGET || 'http://127.0.0.1:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: devPort,
    allowedHosts: true,
    // All backend paths are proxied to the FastAPI dev server.
    // The frontend itself is served by Vite on :5173.
    proxy: {
      '/api':    { target: apiTarget, changeOrigin: true },
      '/auth':   { target: apiTarget, changeOrigin: true },
      '/v1':     { target: apiTarget, changeOrigin: true },
      '/v1beta': { target: apiTarget, changeOrigin: true },
      '/health': { target: apiTarget, changeOrigin: true },
      '/docs':   { target: apiTarget, changeOrigin: true },
      '/openapi.json': { target: apiTarget, changeOrigin: true },
    },
  },
})
