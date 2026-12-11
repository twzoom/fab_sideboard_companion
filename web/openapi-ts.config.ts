import { defineConfig } from "@hey-api/openapi-ts";

// The committed client; `client:check` sets CLIENT_OUT to generate another to compare.
export default defineConfig({
  input: "openapi.json",
  output: process.env.CLIENT_OUT ?? "src/client",
  plugins: [
    { name: "@hey-api/client-fetch", baseUrl: false },
    "@hey-api/typescript",
    "@hey-api/sdk",
    "@tanstack/react-query",
  ],
});
