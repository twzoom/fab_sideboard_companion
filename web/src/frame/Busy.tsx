import { useIsFetching, useIsMutating } from "@tanstack/react-query";
import { useRouterState } from "@tanstack/react-router";
import { useEffect } from "react";

/** Marks the page busy or idle; the screenshot script waits for idle (scripts/ui_screenshots.py). */
export function Busy() {
  const calls = useIsFetching() + useIsMutating();
  const loading = useRouterState({ select: (state) => state.status === "pending" });
  const busy = calls > 0 || loading;
  useEffect(() => {
    document.documentElement.dataset.busy = String(busy);
  }, [busy]);
  return null;
}
