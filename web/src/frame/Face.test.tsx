import { screen, waitFor } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { ANSWERS, openApp } from "../testing/app";

const FANG = "Fang, Dracai of Blades";
const ART = [{ hero: FANG, x: 0.3, y: 0.4 }];

function portraits(): HTMLElement[] {
  return [...document.querySelectorAll<HTMLElement>("[data-art]")];
}

describe("a hero's portrait", () => {
  test("shows the art, centered on the face, when the hero has some", async () => {
    openApp("/decks", { ...ANSWERS, "/api/heroes/art": ART });
    await screen.findByText("Fang aggro");
    await waitFor(() => expect(portraits()).toHaveLength(1));
    const [portrait] = portraits();
    expect(portrait?.style.backgroundImage).toContain(
      `/api/heroes/art/${encodeURIComponent(FANG)}`,
    );
    expect(portrait?.style.backgroundSize).toBe("240% auto");
    // The other deck's hero has none: its initials stay.
    expect(screen.getByText("IR")).toBeVisible();
    expect(screen.queryByText("FA")).toBeNull();
  });

  test.each([
    ["has no art for the hero", { "/api/heroes/art": [] }],
    ["does not know the list", {}],
    ["fails", { "/api/heroes/art": () => new Response("no", { status: 500 }) }],
  ])("keeps the initials when the API %s", async (_name, extra) => {
    openApp("/decks", { ...ANSWERS, ...extra });
    expect(await screen.findByText("FA")).toBeVisible();
    expect(screen.getByText("IR")).toBeVisible();
    expect(portraits()).toHaveLength(0);
  });

  test("keeps the initials while the list loads", async () => {
    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    openApp("/decks", {
      ...ANSWERS,
      "/api/heroes/art": async () => {
        await held;
        return ART;
      },
    });
    expect(await screen.findByText("FA")).toBeVisible();
    release();
    await waitFor(() => expect(portraits()).toHaveLength(1));
  });
});

describe("the deck banner", () => {
  test("has the hero's art behind it when there is some", async () => {
    openApp("/decks/1/deck", { ...ANSWERS, "/api/heroes/art": ART });
    await screen.findByRole("heading", { name: "Fang aggro" });
    await waitFor(() =>
      expect(document.querySelector<HTMLElement>("[data-banner-art]")).not.toBeNull(),
    );
    const art = document.querySelector<HTMLElement>("[data-banner-art]");
    expect(art?.style.backgroundImage).toContain(`/api/heroes/art/${encodeURIComponent(FANG)}`);
    expect(art?.style.backgroundSize).toBe("auto 248px");
  });

  test("is plain without art, and the deck list's banner never has any", async () => {
    openApp("/decks/1/deck", { ...ANSWERS, "/api/heroes/art": [] });
    await screen.findByRole("heading", { name: "Fang aggro" });
    expect(document.querySelector("[data-banner-art]")).toBeNull();
  });

  test("the deck list's banner has no art", async () => {
    openApp("/decks", { ...ANSWERS, "/api/heroes/art": ART });
    await screen.findByText("Fang aggro");
    await waitFor(() => expect(portraits()).toHaveLength(1));
    expect(document.querySelector("[data-banner-art]")).toBeNull();
  });
});
