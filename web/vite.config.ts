import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /api to the API container (SSE included).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    host: true,
    proxy: { "/api": { target: process.env.API_URL ?? "http://localhost:8000", changeOrigin: true } },
  },
});
