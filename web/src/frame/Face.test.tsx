import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { createQueryClient } from "../api";
import { client } from "../client/client.gen";
import { ANSWERS, openApp } from "../testing/app";
import { Face } from "./Banner";

const FANG = "Fang, Dracai of Blades";
const ART = [{ hero: FANG, x: 0.3, y: 0.4 }];

function banners(): HTMLElement[] {
  return [...document.querySelectorAll<HTMLElement>("header[data-art]")];
}

describe("a hero's portrait", () => {
  function showFace(art: unknown) {
    client.setConfig({
      fetch: async () => (art instanceof Response ? art : Response.json(art)),
    });
    render(
      <QueryClientProvider client={createQueryClient()}>
        <Face hero={FANG} />
      </QueryClientProvider>,
    );
  }

  test("shows the art, centered on the face, when the hero has some", async () => {
    showFace(ART);
    await waitFor(() => expect(document.querySelector("[data-art]")).not.toBeNull());
    const portrait = document.querySelector<HTMLElement>("[data-art]");
    expect(portrait?.style.backgroundImage).toContain(
      `/api/heroes/art/${encodeURIComponent(FANG)}`,
    );
    expect(portrait?.style.backgroundSize).toBe("240% auto");
    expect(screen.queryByText("FA")).toBeNull();
  });

  test.each([
    ["has no art for the hero", []],
    ["fails", new Response("no", { status: 500 })],
  ])("keeps the initials when the API %s", async (_name, answer) => {
    showFace(answer);
    expect(await screen.findByText("FA")).toBeVisible();
    expect(document.querySelector("[data-art]")).toBeNull();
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

  test("is plain without art", async () => {
    openApp("/decks/1/deck", { ...ANSWERS, "/api/heroes/art": [] });
    await screen.findByRole("heading", { name: "Fang aggro" });
    expect(document.querySelector("[data-banner-art]")).toBeNull();
  });
});

describe("the deck list's banners", () => {
  test("are the deck page's banner: art where the hero has some, plain elsewhere", async () => {
    openApp("/decks", { ...ANSWERS, "/api/heroes/art": ART });
    await screen.findByRole("heading", { name: "Fang aggro" });
    await waitFor(() => expect(banners()).toHaveLength(1));
    const [withArt] = banners();
    expect(withArt?.querySelector<HTMLElement>("[data-banner-art]")?.style.backgroundSize).toBe(
      "auto 248px",
    );
    // Ira has none: the same banner, plain. The decks page's own banner is not one of the decks.
    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings.map((heading) => heading.textContent)).toEqual([
      "Decks",
      "Fang aggro",
      "Blitz Ira",
    ]);
    expect(document.querySelectorAll("header")).toHaveLength(3);
  });

  test("keep the buttons below the text and the pitch bar", async () => {
    openApp("/decks");
    const heading = await screen.findByRole("heading", { name: "Fang aggro" });
    const banner = heading.closest("header") as HTMLElement;
    const buttons = screen.getAllByRole("button", { name: "Delete" })[0] as HTMLElement;
    expect(banner.contains(buttons)).toBe(false);
    expect(banner.parentElement?.contains(buttons)).toBe(true);
    expect(within(banner).getByRole("img", { name: "red: 3, yellow: 2, blue: 1" })).toBeVisible();
  });

  test("the decks page's top banner has the scene", async () => {
    openApp("/decks");
    await screen.findByRole("heading", { name: "Decks" });
    expect(document.querySelectorAll("[data-banner-scene]")).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "Decks" }).closest("header")).toHaveAttribute(
      "data-scene",
    );
  });
});

describe("the decks page's banner art follows the color scheme", () => {
  test.each(["dark", "light"])("%s", async (scheme) => {
    localStorage.setItem("mantine-color-scheme-value", scheme);
    openApp("/decks");
    await screen.findByRole("heading", { name: "Decks" });
    const scene = document.querySelector<HTMLElement>("[data-banner-scene]");
    expect(scene?.style.backgroundImage).toContain(
      scheme === "light" ? "decksBannerLight" : "decksBanner.jpg",
    );
  });
});

describe("the banner's text stays out of the faded scene layer in both color schemes", () => {
  test.each(["dark", "light"])("%s", async (scheme) => {
    localStorage.setItem("mantine-color-scheme-value", scheme);
    openApp("/decks");
    await screen.findByRole("heading", { name: "Decks" });
    expect(document.documentElement).toHaveAttribute("data-mantine-color-scheme", scheme);
    const heading = screen.getAllByRole("heading", { level: 1 })[0] as HTMLElement;
    expect(heading.closest("header")?.querySelector("[data-banner-scene]")?.contains(heading)).toBe(
      false,
    );
  });
});
