import { useLayoutEffect, useRef } from "react";

/** Where each place of each deck was scrolled to, kept while the app is open. */
const positions = new Map<string, number>();

/**
 * Remember an element's scroll position per `key` (a deck's place), and give it back when the
 * key comes back. Another place's shorter content makes the browser clamp the position, so the
 * element's own position can't be trusted across a switch. Spread the result on the element;
 * `ready` is whether the content is there to scroll.
 */
export function useScrollMemory(key: string, ready: boolean) {
  const ref = useRef<HTMLElement>(null);
  const current = useRef(key);
  current.current = key;
  useLayoutEffect(() => {
    if (ready && ref.current !== null) ref.current.scrollTop = positions.get(key) ?? 0;
  }, [key, ready]);
  return {
    ref,
    onScroll: (event: { currentTarget: HTMLElement }) => {
      positions.set(current.current, event.currentTarget.scrollTop);
    },
  };
}
