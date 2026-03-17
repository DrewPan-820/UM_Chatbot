import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:7100',
        changeOrigin: true,
        timeout: 120000,        // 代理超时 120 秒（V2 RAG 需要较长处理时间）
        proxyTimeout: 120000,   // 后端响应超时 120 秒
      },
    },
  },
})
