import { createContext, type RefObject, useContext, useEffect } from "react";

/**
 * Asks what to do with a tab's unsaved changes before they are dropped; `true`: go on.
 * `updating`: the deck is about to be updated, not left.
 */
export type Ask = (updating: boolean) => Promise<boolean>;

/** The open tab's question, held by the frame for its own actions. */
export const UnsavedAsk = createContext<RefObject<Ask | null>>({ current: null });

/** Give the frame this tab's question; `null` while nothing is unsaved. */
export function useUnsavedAsk(ask: Ask | null): void {
  const held = useContext(UnsavedAsk);
  useEffect(() => {
    held.current = ask;
    return () => {
      held.current = null;
    };
  });
}
