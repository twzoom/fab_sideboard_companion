import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test } from "vitest";
import type { DeckOut } from "../client/types.gen";
import { forgetScrollPositions, savedScroll } from "../frame/scrollMemory";
import { ANSWERS, deckPage, FANG, openApp } from "../testing/app";

const DECK: DeckOut = {
  ...deckPage(FANG),
  metrics: [
    { label: "Decklist", value: 80, caption: "" },
    { label: "Main Cards", value: 66, caption: "60 deck cards + 6 equipment" },
  ],
  flags: [
    {
      level: "warning",
      code: "x",
      message: "Only one copy of a card is legal.",
      subject: "s",
      fingerprint: "f1",
    },
  ],
  zones: [
    {
      label: "Main",
      total: 5,
      lines: [
        { count: 3, key: { name: "Red card", pitch: 1 }, icon: "" },
        { count: 2, key: { name: "Pitchless card", pitch: 0 }, icon: "" },
      ],
    },
    {
      label: "Main-deck equipment",
      total: 1,
      lines: [{ count: 1, key: { name: "Helm", pitch: 0 }, icon: "head" }],
    },
    {
      label: "Sideboard",
      total: 1,
      lines: [{ count: 1, key: { name: "Blue card", pitch: 3 }, icon: "" }],
    },
  ],
};

beforeEach(forgetScrollPositions);

function open(deck: DeckOut = DECK) {
  return openApp("/decks/1/deck", { ...ANSWERS, "/api/decks/1": deck });
}

test("shows the counts with their breakdown", async () => {
  open();
  expect(await screen.findByText("Main Cards")).toBeVisible();
  expect(screen.getByText("66")).toBeVisible();
  expect(screen.getByText("60 deck cards + 6 equipment")).toBeVisible();
});

test("lists the cards by zone and the equipment beside them", async () => {
  open();
  const main = within(await screen.findByRole("region", { name: "Main" }));
  expect(main.getByText("Red card")).toBeVisible();
  expect(main.getByText("Pitchless card")).toBeVisible();
  expect(
    within(screen.getByRole("region", { name: "Sideboard" })).getByText("Blue card"),
  ).toBeVisible();
  const aside = within(screen.getByRole("complementary"));
  expect(aside.getByRole("region", { name: "Main-deck equipment" })).toBeVisible();
  expect(aside.getByText("Helm")).toBeVisible();
  expect(aside.getByText("Only one copy of a card is legal.")).toBeVisible();
});

test("says when the default loadout needs a pick", async () => {
  open({ ...DECK, loadout_pick: "open" });
  expect(await screen.findByText(/still needs a pick/)).toBeVisible();
});

test("an unreadable deck shows its problem and no page", async () => {
  open({ ...DECK, problem: "Can't be read.", metrics: [], zones: [], flags: [] });
  expect(await screen.findByText("Can't be read.")).toBeVisible();
  expect(screen.queryByText("Decklist")).toBeNull();
});

test("the scroll position stays when switching places and coming back", async () => {
  open();
  await screen.findByText("Main Cards");
  const content = document.querySelector<HTMLElement>("main[data-scroll]") as HTMLElement;
  content.scrollTop = 300;
  fireEvent.scroll(content);
  expect(savedScroll("1|/decks/$deckId/deck")).toBe(300);
  await userEvent.click(screen.getByRole("link", { name: "Matchups" }));
  // A shorter page: the browser clamps the position and says so, under the new place's key.
  content.scrollTop = 0;
  fireEvent.scroll(content);
  expect(savedScroll("1|/decks/$deckId/deck")).toBe(300);
  await userEvent.click(screen.getByRole("link", { name: "Deck" }));
  await screen.findByText("Main Cards");
  expect(content.scrollTop).toBe(300);
});

test("equipment shows its icon, other cards their pitch", async () => {
  open();
  const aside = within(await screen.findByRole("complementary"));
  expect(await aside.findByRole("img", { name: "head" })).toBeVisible();
  const main = within(screen.getByRole("region", { name: "Main" }));
  expect(main.queryByRole("img")).toBeNull();
});
