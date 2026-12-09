/// <reference types="vitest" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the dashboard runs on :3000 and forwards /api to the Django server, so the browser sees one origin
// (no CORS settings needed). In production nginx does the same job (see docs/DEPLOY.md).
const backend = process.env.VITE_BACKEND_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: { port: 3000, proxy: { "/api": backend, "/widget.js": backend } },
  test: { environment: "jsdom", setupFiles: ["./src/test/setup.ts"], globals: true, css: false },
});
