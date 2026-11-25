/// <reference types="vitest" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the browser talks to Vite (port 5173); anything under /api is forwarded to the Python backend.
// Set VITE_API_TARGET to point at a different backend (default http://127.0.0.1:8000).
const apiTarget = process.env.VITE_API_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { port: Number(process.env.VITE_PORT ?? 5173), proxy: { "/api": apiTarget } },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test/setup.ts"],
    css: false,
  },
});
