/// <reference types="vitest/config" />
// Vite: the dev server (npm run dev -> http://localhost:5173) and the test runner settings (Vitest).
import { realpathSync } from "node:fs";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, searchForWorkspaceRoot } from "vite";

const API = "http://127.0.0.1:8000"; // the FastAPI backend: uv run python -m dalalbot.api

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    // Calls to these paths go to the backend, so the browser sees ONE address (no CORS needed).
    proxy: {
      "/threads": API,
      "/charts": API,
      "/health": API,
    },
    // node_modules is a junction to a folder outside OneDrive (see install-deps.mjs); allow Vite to serve from it.
    fs: { allow: [searchForWorkspaceRoot(process.cwd()), realpathSync("node_modules")] },
  },
  // Plotly alone is ~4.6 MB. It is already split off and only downloaded when a chart appears.
  build: { chunkSizeWarningLimit: 5000 },
  test: {
    environment: "happy-dom", // a fake browser DOM, so components can render in Node
    setupFiles: ["./src/test-setup.ts"],
  },
});
