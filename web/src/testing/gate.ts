import { waitFor } from "@testing-library/react";
import { expect } from "vitest";

/** Holds answers of the made-up API back until the test lets them go, whatever the machine's speed. */
export function gate() {
  const held: (() => void)[] = [];
  return {
    hold: () => new Promise<void>((resolve) => held.push(resolve)),
    /** Let the oldest held answer go; waits until there is one. */
    async next() {
      await waitFor(() => expect(held.length).toBeGreaterThan(0));
      held.shift()?.();
    },
  };
}
