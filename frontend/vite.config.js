import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
// In dev, forward API + WebSocket calls to the FastAPI server
export default defineConfig({ plugins: [react()],
  server: { proxy: { '/api': 'http://localhost:8000', '/ws': { target: 'ws://localhost:8000', ws: true } } } })
