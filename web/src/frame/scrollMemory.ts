import { useLayoutEffect, useRef } from "react";

/** Where each place of each deck was scrolled to, kept while the app is open. */
const positions = new Map<string, { top: number; left: number }>();

/** Forget every position (for tests). */
export function forgetScrollPositions(): void {
  positions.clear();
}

/** Forget the position of one place. */
export function forgetScroll(key: string): void {
  positions.delete(key);
}

/** The saved vertical position of a place; 0 for one never scrolled. */
export function savedScroll(key: string): number {
  return positions.get(key)?.top ?? 0;
}

/**
 * Remember an element's scroll position per `key` (a deck's place), and give it back when the
 * key comes back. Another place's shorter content makes the browser clamp the position, so the
 * element's own position can't be trusted across a switch. Spread the result on the element;
 * `ready` is whether the content is there to scroll.
 */
export function useScrollMemory<T extends HTMLElement = HTMLElement>(key: string, ready: boolean) {
  const ref = useRef<T>(null);
  useLayoutEffect(() => {
    if (!ready || ref.current === null) return;
    const { top, left } = positions.get(key) ?? { top: 0, left: 0 };
    ref.current.scrollTop = top;
    ref.current.scrollLeft = left;
  }, [key, ready]);
  return {
    ref,
    onScroll: (event: { currentTarget: HTMLElement }) => {
      const { scrollTop, scrollLeft } = event.currentTarget;
      positions.set(key, { top: scrollTop, left: scrollLeft });
    },
  };
}
