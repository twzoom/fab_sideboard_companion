import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { CauseOut, ReviewOut, UpdatedOut } from "../client/types.gen";
import { ANSWERS, deckPage, IRA, openApp } from "../testing/app";

const RED = { name: "Red card", pitch: 1 as const };

const ROW: CauseOut["rows"][number] = {
  plan: { hero: "Fang, Dracai of Blades", kind: "plain", name: "" },
  label: "Fang",
  change: "In: 1 Red card",
  offered: ["follow", "preserve"],
  chosen: "follow",
  error: null,
  follow_only: false,
};

const CAUSE: CauseOut = {
  ref: "c1",
  title: "Added to the main deck: Red card +1 main",
  default: "follow",
  can_preserve_all: true,
  rows: [ROW],
};

const REVIEW: ReviewOut = {
  state: "review",
  name: "Blitz Ira",
  changes: ["1 Red card added"],
  breaks: [
    {
      rule_id: "r1",
      card: RED,
      text: "Rule: Red card was cut from the decklist",
      fixes: [{ kind: "drop", card: null, text: "Drop the rule" }],
      chosen: null,
      heroes: ["Fang"],
    },
  ],
  causes: [CAUSE],
  matchups: 1,
  preserving: 0,
  blockers: [],
  problem: null,
  can_apply: true,
  core: [],
};

const DONE: UpdatedOut = {
  deck_id: 2,
  deck_name: "Blitz Ira",
  pending: false,
  version_added: true,
  matchups_created: 0,
  matchups_waiting: false,
  warnings: [],
};

const PENDING = { ...ANSWERS, "/api/decks/2": deckPage(IRA) };

test("choices are saved at once and Finish review opens Matchups with a banner", async () => {
  const sent: unknown[] = [];
  const { history } = openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": REVIEW,
    "/api/decks/2/review/choice": async (request: Request) => {
      sent.push(await request.json());
      return {
        ...REVIEW,
        preserving: 1,
        causes: [{ ...CAUSE, rows: [{ ...ROW, chosen: "preserve" }] }],
      };
    },
    "/api/decks/2/review/apply": DONE,
  });
  expect(await screen.findByText("Rules this update breaks · 1")).toBeVisible();
  expect(
    screen.getByText("Added to the main deck: Red card +1 main · default apply"),
  ).toBeVisible();
  await userEvent.click(screen.getByText("Ignore"));
  await waitFor(() =>
    expect(sent).toEqual([
      {
        ref: "c1",
        plan: { hero: "Fang, Dracai of Blades", kind: "plain", name: "" },
        choice: "preserve",
      },
    ]),
  );
  await userEvent.click(screen.getByRole("button", { name: "Finish review" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/2/matchups"));
  expect(await screen.findByText("Deck updated.")).toBeVisible();
  expect(screen.queryByText(/No matchup needed a review/)).toBeNull();
});

test("a fix is chosen and cleared", async () => {
  const sent: unknown[] = [];
  openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": REVIEW,
    "/api/decks/2/review/fix": async (request: Request) => {
      sent.push(await request.json());
      return REVIEW;
    },
  });
  await userEvent.click(await screen.findByRole("radio", { name: "Drop the rule" }));
  await waitFor(() =>
    expect(sent).toEqual([{ rule_id: "r1", card: RED, kind: "drop", replacement: null }]),
  );
});

test("Finish review waits while an Ignore has an error", async () => {
  openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": { ...REVIEW, can_apply: false, blockers: ["Fang: no luck"] },
  });
  expect(await screen.findByRole("button", { name: "Finish review" })).toBeDisabled();
  expect(screen.getByText(/Fang: no luck: switch it to Apply/)).toBeVisible();
});

test("a deck without a review goes back to Matchups", async () => {
  const { history } = openApp("/decks/1/review", {
    ...ANSWERS,
    "/api/decks/1/review": () =>
      Response.json({ error: { code: "no_review", message: "none" } }, { status: 404 }),
  });
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
});

test("a sync that waits for a loadout pick says so and offers Discard", async () => {
  let discarded = false;
  const needsPick = { ...REVIEW, state: "needs_pick", breaks: [], causes: [], changes: [] };
  const { history } = openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": (request: Request) => {
      if (request.method !== "DELETE") return needsPick;
      discarded = true;
      return new Response(null, { status: 204 });
    },
    "/api/decks/2/matchups": { rows: [] },
  });
  expect(await screen.findByText("This update waits for a default loadout pick")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Finish review" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Discard" }));
  expect(await screen.findByText("Discard this review?")).toBeVisible();
  expect(history.location.pathname).toBe("/decks/2/review");
  await userEvent.click(screen.getByRole("button", { name: "Yes, discard" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/2/matchups"));
  expect(discarded).toBe(true);
});

test("a deck with a pending review shows the banner and disables Update", async () => {
  openApp("/decks/2/matchups", { ...PENDING, "/api/decks/2/matchups": { rows: [] } });
  expect(await screen.findByText("Review pending")).toBeVisible();
  expect(screen.getByRole("button", { name: "Update from Fabrary" })).toBeDisabled();
  expect(screen.getByRole("link", { name: "Open review" })).toBeVisible();
});

test("a core toggle is saved at once and a filled button means core", async () => {
  const sent: unknown[] = [];
  const row = { card: RED, core: true, why: "new in the main deck, no matchup boards it" };
  openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": { ...REVIEW, core: [row] },
    "/api/decks/2/review/core": async (request: Request) => {
      sent.push(await request.json());
      return { ...REVIEW, core: [{ ...row, core: false }] };
    },
  });
  expect(await screen.findByText("Core tags · 1")).toBeVisible();
  const toggle = screen.getByRole("button", { name: "Unlock Red card as core" });
  expect(toggle).toHaveAttribute("aria-pressed", "true");
  await userEvent.click(toggle);
  await waitFor(() => expect(sent).toEqual([{ card: RED, core: false }]));
  expect(await screen.findByRole("button", { name: "Lock Red card as core" })).toHaveAttribute(
    "aria-pressed",
    "false",
  );
});

test("a review with only core suggestions shows no matchup text", async () => {
  const row = { card: RED, core: true, why: "new in the main deck, no matchup boards it" };
  openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": { ...REVIEW, breaks: [], causes: [], matchups: 0, core: [row] },
  });
  expect(await screen.findByText("Core tags · 1")).toBeVisible();
  expect(screen.queryByText(/Causes ·/)).toBeNull();
  expect(screen.queryByText(/matchups change when you finish/)).toBeNull();
});

const NO_REVIEW = () =>
  Response.json({ error: { code: "no_review", message: "none" } }, { status: 404 });

test("the next review opens after one was finished", async () => {
  let pending = true;
  const { history } = openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": () => (pending ? REVIEW : NO_REVIEW()),
    "/api/decks/2/review/apply": () => {
      pending = false;
      return DONE;
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Finish review" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/2/matchups"));
  await screen.findByText("Deck updated.");
  pending = true;
  await userEvent.click(screen.getByRole("link", { name: "Open review" }));
  expect(await screen.findByText("Rules this update breaks · 1")).toBeVisible();
  expect(history.location.pathname).toBe("/decks/2/review");
});

test("quick choices are saved in turn, and Finish waits for them", async () => {
  const sent: string[] = [];
  const answer: (() => void)[] = [];
  const slow = (name: string) => async () => {
    sent.push(name);
    await new Promise<void>((resolve) => answer.push(resolve));
    return REVIEW;
  };
  openApp("/decks/2/review", {
    ...PENDING,
    "/api/decks/2/review": REVIEW,
    "/api/decks/2/review/fix": slow("fix"),
    "/api/decks/2/review/choice": slow("choice"),
    "/api/decks/2/review/apply": slow("apply"),
  });
  await userEvent.click(await screen.findByRole("radio", { name: "Drop the rule" }));
  await userEvent.click(screen.getByText("Ignore"));
  await userEvent.click(screen.getByRole("button", { name: "Finish review" }));
  expect(sent).toEqual(["fix"]);
  answer[0]?.();
  await waitFor(() => expect(sent).toEqual(["fix", "choice"]));
  answer[1]?.();
  await waitFor(() => expect(sent).toEqual(["fix", "choice", "apply"]));
});
