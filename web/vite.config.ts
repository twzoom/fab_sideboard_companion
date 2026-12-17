import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const API = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    // The API answers only requests for its own host.
    proxy: { "/api": { target: API, changeOrigin: true } },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/testing/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    // Room for several of the waits of `testing/setup.ts`.
    testTimeout: 30_000,
  },
});
