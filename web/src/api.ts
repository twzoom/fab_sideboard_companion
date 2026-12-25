import { QueryClient } from "@tanstack/react-query";
import { client } from "./client/client.gen";
import type { ErrorOut, Format } from "./client/types.gen";

// The API serves the app: same origin (in development, through Vite's proxy).
client.setConfig({ baseUrl: window.location.origin });

/**
 * A local server either answers or is not running: no retries. It answers without a network too,
 * so nothing waits for the browser to be online.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, networkMode: "always" },
      mutations: { networkMode: "always" },
    },
  });
}

function isErrorOut(error: unknown): error is ErrorOut {
  return typeof error === "object" && error !== null && "error" in error;
}

/** What to tell the user about a failed call: the API's own message when it answered. */
export function errorMessage(error: unknown): string {
  if (isErrorOut(error)) return error.error.message;
  return "The app does not answer. Check that it is still running, then reload this page.";
}

export const FORMAT_NAMES: Record<Format, string> = {
  CC: "Classic Constructed",
  SAGE: "Silver Age",
  LL: "Living Legend",
};
