import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// 产物直接输出到项目根目录 web_dist/（随 Python 一起打包，运行时不依赖 Node）。
export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: "../web_dist",
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 1500,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:18567", changeOrigin: false },
      "/ws": { target: "ws://127.0.0.1:18567", ws: true, changeOrigin: false },
    },
  },
});
