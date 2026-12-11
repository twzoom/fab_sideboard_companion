import { useLayoutEffect, useRef } from "react";

/** Where each place of each deck was scrolled to, kept while the app is open. */
const positions = new Map<string, number>();

/** Forget every position (for tests). */
export function forgetScrollPositions(): void {
  positions.clear();
}

/** The saved position of a place; 0 for one never scrolled. */
export function savedScroll(key: string): number {
  return positions.get(key) ?? 0;
}

/**
 * Remember an element's scroll position per `key` (a deck's place), and give it back when the
 * key comes back. Another place's shorter content makes the browser clamp the position, so the
 * element's own position can't be trusted across a switch. Spread the result on the element;
 * `ready` is whether the content is there to scroll.
 */
export function useScrollMemory(key: string, ready: boolean) {
  const ref = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (ready && ref.current !== null) ref.current.scrollTop = savedScroll(key);
  }, [key, ready]);
  return {
    ref,
    onScroll: (event: { currentTarget: HTMLElement }) => {
      positions.set(key, event.currentTarget.scrollTop);
    },
  };
}
