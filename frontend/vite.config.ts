import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 开发时把 /api 与 /guide 代理到 FastAPI：两端只访问 Vite 一个源，无需跨域配置。
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/guide': 'http://127.0.0.1:8000',
    },
  },
})
