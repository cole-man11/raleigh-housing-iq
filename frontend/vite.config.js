import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 3000,
    proxy: {
      '/alerts': 'http://app:8000',
      '/listing': 'http://app:8000',
      '/feedback': 'http://app:8000',
      '/api': 'http://app:8000',
      '/health': 'http://app:8000',
    },
  },
})
