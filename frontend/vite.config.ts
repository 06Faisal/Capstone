import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

/** While developing, /api goes to the backend on port 8000, so the app talks to it exactly as it does when deployed. */
const backend = { "/api": { target: "http://localhost:8000", rewrite: (p: string) => p.replace(/^\/api/, "") } };

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  server: { proxy: backend },
  preview: { proxy: backend },
  build: { sourcemap: false },
});
