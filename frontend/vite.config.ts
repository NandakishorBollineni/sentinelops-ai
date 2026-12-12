import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API is proxied in development so the browser sees one origin and the
// backend's CORS list stays short. In production the frontend is served behind
// the same host as the API (see docs/deployment).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.VITE_API_PROXY_TARGET ?? "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
