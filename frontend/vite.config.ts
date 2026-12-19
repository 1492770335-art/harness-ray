import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Vite 开发服务器配置：监听本机 5173 端口，把所有 /api 和 /health 请求无缝转给 Python 后端 (8787)
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8787",
        changeOrigin: true,
      },
      "/health": {
        target: "http://127.0.0.1:8787",
        changeOrigin: true,
      },
    },
  },
});
