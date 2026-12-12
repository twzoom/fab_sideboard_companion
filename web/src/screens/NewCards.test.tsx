import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { NewCardsOut } from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";

const PLAN = { hero: "Fang, Dracai of Blades", kind: "plain" as const, name: "" };

const FOUND: NewCardsOut = {
  cards: [
    {
      key: { name: "Anothos", pitch: 0 },
      matchups: [
        {
          plan: PLAN,
          label: "Fang",
          reasons: ['"Wall" equips Talishar, also tagged wall'],
          flag: "New sideboard card Anothos: reason.",
        },
      ],
    },
  ],
};

const TAB = {
  rows: [
    {
      plan: PLAN,
      label: "Fang",
      status: "ready",
      flags: 0,
    },
  ],
  not_started: [],
  unreleased: [],
  covered: [],
  archived: [],
  archive_suggestions: [],
  deck_target: 60,
  message: null,
};

test("the box lists the new cards and Dismiss drops one", async () => {
  const dismissed: unknown[] = [];
  openApp("/decks/1/matchups", {
    ...ANSWERS,
    "/api/decks/1/matchups": TAB,
    "/api/decks/1/new-cards": FOUND,
    "/api/decks/1/new-cards/dismiss": async (request: Request) => {
      dismissed.push(await request.json());
      return new Response(null, { status: 204 });
    },
  });
  expect(await screen.findByText("New sideboard cards (1)")).toBeVisible();
  expect(screen.getByText("Anothos")).toBeVisible();
  expect(screen.getByRole("link", { name: "Open matchup" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await waitFor(() => expect(dismissed).toEqual([{ card: { name: "Anothos", pitch: 0 } }]));
});
