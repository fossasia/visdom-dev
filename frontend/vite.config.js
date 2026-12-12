/* global process */
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  return {
    plugins: [react()],
    ...(process.env.VITEST ? { esbuild: { jsx: 'automatic' } } : {}),
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: './src/test/setup.js',
      css: false,
    },
    server: {
      proxy: {
        '/api': {
          target: env.VITE_API_URL || 'http://localhost:8085',
          changeOrigin: true,
        },
        '^/admin(?:[/?]|$)': {
          target: env.VITE_API_URL || 'http://localhost:8085',
          // The gateway uses the browser's host for console links and form submissions.
          changeOrigin: false,
        },
        '/vis': {
          target: env.VITE_VISDOM_URL || 'http://localhost:8097',
          changeOrigin: true,
          ws: true,
        }
      }
    }
  }
})

