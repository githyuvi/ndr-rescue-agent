import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // changeOrigin stays false: the API compares the Origin header with Host for console writes.
      "/api": { target: process.env.API_TARGET ?? "http://127.0.0.1:8000", changeOrigin: false },
    },
  },
});
