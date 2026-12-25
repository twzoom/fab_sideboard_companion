import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { NewCardsOut } from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";
import { gate } from "../testing/gate";
import { page, row, tab } from "../testing/matchups";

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

const TAB = tab({ rows: [row("Fang", { plan: PLAN })], not_started: [] });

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

test("the box is fetched again when another plan opens", async () => {
  let found = FOUND;
  openApp("/decks/1/matchups", {
    ...ANSWERS,
    "/api/decks/1/matchups": tab(),
    "/api/decks/1/matchup": (request: Request) =>
      page(new URL(request.url).searchParams.get("hero") ?? ""),
    "/api/decks/1/new-cards": () => found,
  });
  expect(await screen.findByText("New sideboard cards (1)")).toBeVisible();
  await screen.findByRole("heading", { name: "Dorinthea" });
  // An edit brought the card in.
  found = { cards: [] };
  await userEvent.click(screen.getByRole("link", { name: /^Fang/ }));
  await screen.findByRole("heading", { name: "Fang" });
  await waitFor(() => expect(screen.queryByText("New sideboard cards (1)")).toBeNull());
});

test("a dismissal that works clears the error of the one before", async () => {
  let tries = 0;
  openApp("/decks/1/matchups", {
    ...ANSWERS,
    "/api/decks/1/matchups": TAB,
    "/api/decks/1/new-cards": FOUND,
    "/api/decks/1/new-cards/dismiss": () => {
      tries += 1;
      return tries === 1
        ? Response.json({ error: { code: "refused", message: "Not now." } }, { status: 422 })
        : new Response(null, { status: 204 });
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
  expect(await screen.findByText("Not now.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await waitFor(() => expect(tries).toBe(2));
  await waitFor(() => expect(screen.queryByText("Not now.")).toBeNull());
});

test("a new-card line that is dismissed at the second try drops the error", async () => {
  const held = gate();
  let tries = 0;
  openApp("/decks/1/matchups", {
    ...ANSWERS,
    "/api/decks/1/matchups": TAB,
    "/api/decks/1/matchup": page("Fang", { plan: PLAN }),
    "/api/decks/1/matchup/new-cards": FOUND,
    "/api/decks/1/new-cards/dismiss-matchup": async () => {
      tries += 1;
      if (tries === 1) {
        return Response.json({ error: { code: "refused", message: "Not now." } }, { status: 422 });
      }
      await held.hold();
      return new Response(null, { status: 204 });
    },
  });
  await screen.findByText("New sideboard card Anothos: reason.");
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  expect(await screen.findByText("Not now.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
  await waitFor(() => expect(screen.queryByText("Not now.")).toBeNull());
  await held.next();
});
