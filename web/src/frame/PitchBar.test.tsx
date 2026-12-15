import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import type { Pitch, ZoneOut } from "../client/types.gen";
import { barCounts, PitchBar } from "./PitchBar";

function zone(label: string, ...lines: [number, Pitch][]): ZoneOut {
  return {
    label,
    total: lines.reduce((sum, [count]) => sum + count, 0),
    lines: lines.map(([count, pitch]) => ({
      count,
      key: { name: `Card ${pitch}`, pitch },
      icon: "",
    })),
  };
}

describe("the color bar", () => {
  test("counts the main deck by pitch, then all equipment", () => {
    const zones = [
      zone("Main", [2, 0], [3, 1], [1, 4]),
      zone("Main-deck equipment", [1, 0], [1, 0]),
      zone("Sideboard", [5, 1]),
      zone("Sideboard equipment", [2, 0]),
      zone("Demi-Heroes", [1, 0]),
    ];
    expect(barCounts(zones)).toEqual([2, 3, 0, 0, 1, 4]);
  });

  test("has no counts without a main deck", () => {
    expect(barCounts([zone("Sideboard", [1, 1])])).toBeUndefined();
  });

  test("names every section with its count, in order, and hides empty ones", () => {
    render(<PitchBar counts={[2, 3, 0, 1, 4, 5]} />);
    const bar = screen.getByRole("img");
    expect(bar).toHaveAttribute(
      "aria-label",
      "0 pitch: 2, red: 3, blue: 1, 4 pitch: 4, equipment: 5",
    );
    expect(bar).toHaveAttribute("title", bar.getAttribute("aria-label"));
    const sections = Array.from(bar.querySelectorAll<HTMLElement>("i"));
    expect(sections.map((section) => section.style.flexGrow)).toEqual(["2", "3", "1", "4", "5"]);
    expect(sections[0]?.style.background).toBe("rgb(240, 248, 255)");
    expect(sections[3]?.style.background).toBe("rgb(52, 21, 57)");
    expect(sections[4]?.style.background).toBe("rgb(97, 97, 97)");
  });

  test("shows nothing for an unreadable deck", () => {
    render(<PitchBar counts={[]} />);
    expect(screen.queryByRole("img")).toBeNull();
  });
});
