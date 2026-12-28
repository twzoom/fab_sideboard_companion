import { createBrowserHistory } from "@tanstack/react-router";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test } from "vitest";
import type { DeckOut, EditOut, TagsOut } from "../client/types.gen";
import { forgetScrollPositions, savedScroll } from "../frame/scrollMemory";
import { ANSWERS, deckPage, editPage, FANG, openApp, TAGS } from "../testing/app";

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
      fingerprint: "f1",
    },
  ],
};

beforeEach(forgetScrollPositions);

function open(extra: Record<string, unknown> = {}, deck: DeckOut = DECK) {
  const edit = { ...editPage(), metrics: deck.metrics };
  return openApp("/decks/1/deck", {
    ...ANSWERS,
    "/api/decks/1": deck,
    "/api/decks/1/edit": edit,
    ...extra,
  });
}

/** An edit that has one copy of the red card moved to the sideboard. */
function moved(): EditOut {
  const edit = editPage();
  return {
    ...edit,
    metrics: DECK.metrics,
    draft: "d1",
    dirty: true,
    can_save: true,
    rows: edit.rows.map((row) =>
      row.key.name === "Red card" ? { ...row, side: 1, main: 2, differs: true } : row,
    ),
  };
}

const json = (body: unknown, status = 200) => Response.json(body, { status });
const noContent = () => new Response(null, { status: 204 });

/** An answer that keeps the request bodies it got. */
function recorder(answer: unknown = noContent) {
  const seen: unknown[] = [];
  const handler = async (request: Request) => {
    const text = await request.text();
    seen.push(text === "" ? null : JSON.parse(text));
    return typeof answer === "function" ? answer() : answer;
  };
  return { seen, handler };
}

/** The Save bar is always there; without a change its buttons do nothing. */
function expectUnchanged() {
  const bar = within(screen.getByRole("region", { name: "Unsaved changes" }));
  expect(bar.getByRole("button", { name: "Save" })).toBeDisabled();
  expect(bar.getByRole("button", { name: "Cancel" })).toBeDisabled();
}

test("shows the counts with their breakdown and the checks", async () => {
  open();
  expect(await screen.findByText("Main Cards")).toBeVisible();
  expect(screen.getByText("66")).toBeVisible();
  expect(screen.getByText("60 deck cards + 6 equipment")).toBeVisible();
  expect(screen.getByText("Only one copy of a card is legal.")).toBeVisible();
});

test("one list of cards with main and sideboard counts, tags and the core lock", async () => {
  open();
  const list = within(await screen.findByRole("list", { name: "Cards" }));
  expect(list.getAllByRole("listitem")).toHaveLength(2);
  expect(list.getByText("Red card")).toBeVisible();
  expect(list.getByText("3 / 0")).toBeVisible();
  expect(list.getByText("1 / 1")).toBeVisible();
  expect(await list.findByText("ally")).toBeVisible();
  expect(list.queryByText("type:attack")).toBeNull();
  expect(list.getByRole("button", { name: "Unlock Pitchless card as core" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expectUnchanged();
});

test("says when the default loadout needs a pick", async () => {
  open({}, { ...DECK, loadout_pick: "open" });
  expect(await screen.findByText(/still needs a pick/)).toBeVisible();
});

test("an unreadable deck shows its problem and no page", async () => {
  open({}, { ...DECK, problem: "Can't be read.", metrics: [], zones: [], flags: [] });
  expect(await screen.findByText("Can't be read.")).toBeVisible();
  expect(screen.queryByText("Decklist")).toBeNull();
});

test("a move shows at once with the Save bar, and Cancel goes back", async () => {
  const move = recorder(moved());
  const cancel = recorder();
  open({ "/api/decks/1/edit/moves": move.handler, "/api/edits": cancel.handler });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  expect(await screen.findByText("2 / 1")).toBeVisible();
  expect(move.seen).toEqual([{ draft: null, name: "Red card", pitch: 1, to_sideboard: true }]);
  const bar = within(screen.getByRole("region", { name: "Unsaved changes" }));
  expect(bar.getByRole("button", { name: "Save" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "Deck settings" })).toBeDisabled();
  await userEvent.click(bar.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(cancel.seen).toHaveLength(1));
  await waitFor(expectUnchanged);
  expect(await screen.findByText("3 / 0")).toBeVisible();
});

test("the next move carries the draft of the one before", async () => {
  const move = recorder(moved());
  open({ "/api/decks/1/edit/moves": move.handler });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  await screen.findByText("2 / 1");
  await userEvent.click(screen.getByRole("button", { name: "Move Red card to sideboard" }));
  await waitFor(() => expect(move.seen).toHaveLength(2));
  expect(move.seen.map((body) => (body as { draft: string | null }).draft)).toEqual([null, "d1"]);
});

test("Save writes the draft, says what happened and idles the bar", async () => {
  open({
    "/api/decks/1/edit/moves": moved(),
    "/api/decks/1/edit/save": {
      message: "Saved Fang aggro: a new version.",
      pending: false,
      version_added: true,
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  await userEvent.click(await screen.findByRole("button", { name: "Save" }));
  expect(await screen.findByText("Saved Fang aggro: a new version.")).toBeVisible();
  await waitFor(expectUnchanged);
});

test("an expired draft goes back to the saved deck and says so", async () => {
  open({
    "/api/decks/1/edit/moves": moved(),
    "/api/decks/1/edit/items": json(
      { error: { code: "draft_not_found", message: "No draft has that id (it expired)." } },
      404,
    ),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  await screen.findByText("2 / 1");
  await userEvent.click(screen.getByRole("button", { name: /Helm/ }));
  expect(await screen.findByText(/it expired/)).toBeVisible();
  expect(await screen.findByText("3 / 0")).toBeVisible();
});

test("a locked deck shows why and can't be edited", async () => {
  const edit: EditOut = {
    ...editPage(),
    locked: true,
    notice: "A review is waiting for this deck.",
  };
  open({ "/api/decks/1/edit": edit });
  expect(await screen.findByText("A review is waiting for this deck.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Move Red card to sideboard" })).toBeDisabled();
  expect(screen.getByRole("button", { name: /Helm/ })).toBeDisabled();
});

test("an edit that can't be saved yet says what to pick", async () => {
  const edit: EditOut = { ...moved(), can_save: false, missing: ["ranged weapon"] };
  open({ "/api/decks/1/edit/moves": edit });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  expect(await screen.findByText("Pick ranged weapon to save.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
});

test("equipment is one button per item; a click sends the slot and the item", async () => {
  const item = recorder(moved());
  open({ "/api/decks/1/edit/items": item.handler });
  const equipment = within(await screen.findByRole("region", { name: "Equipment" }));
  expect(equipment.getByText("Head")).toBeVisible();
  await userEvent.click(equipment.getByRole("button", { name: /Helm/ }));
  await waitFor(() =>
    expect(item.seen).toEqual([{ draft: null, row: "Head", name: "Helm", pitch: 0, number: 0 }]),
  );
});

test("an item the hero can't use is disabled with the reason", async () => {
  const edit = editPage();
  for (const row of edit.equipment.rows) {
    row.chips = row.chips.map((chip) => ({ ...chip, worn: false, reason: "Too heavy" }));
  }
  open({ "/api/decks/1/edit": edit });
  const button = await screen.findByRole("button", { name: /Helm/ });
  expect(button).toBeDisabled();
  expect(button).toHaveAttribute("title", "Too heavy");
});

test("a tag is added at once", async () => {
  const roles = recorder();
  open({ "/api/decks/1/tags/roles": roles.handler });
  await userEvent.click(await screen.findByRole("button", { name: "Add tag to Red card" }));
  await userEvent.type(
    screen.getByRole("textbox", { name: "New tag for Red card" }),
    "defense{Enter}",
  );
  await waitFor(() =>
    expect(roles.seen).toEqual([{ name: "Red card", pitch: 1, tags: ["ally", "defense"] }]),
  );
});

test("the core lock is set at once", async () => {
  const core = recorder();
  open({ "/api/decks/1/tags/core": core.handler });
  await userEvent.click(await screen.findByRole("button", { name: "Lock Red card as core" }));
  await waitFor(() => expect(core.seen).toEqual([{ name: "Red card", pitch: 1, locked: true }]));
});

test("a tag opens its card order; the ends can't move out", async () => {
  const order = recorder();
  open({ "/api/decks/1/tags/order": order.handler });
  await userEvent.click(await screen.findByRole("button", { name: "ally · role · 1 card" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByRole("button", { name: "Move Red card up" })).toBeDisabled();
  expect(dialog.getByRole("button", { name: "Move Other down" })).toBeDisabled();
  await userEvent.click(dialog.getByRole("button", { name: "Move Red card down" }));
  await waitFor(() =>
    expect(order.seen).toEqual([{ tag: "ally", name: "Red card", pitch: 1, index: 1 }]),
  );
});

/** Two combined tags: one with cards, and one made of it and a tag no card has now. */
const COMBINED: TagsOut = {
  ...TAGS,
  options: [
    ...TAGS.options,
    { tag: "Openers", kind: "combined", cards: 2, label: "Openers · combined · 2 cards" },
  ],
  rankings: [...TAGS.rankings, { tag: "Openers", rows: TAGS.rankings[0]?.rows ?? [] }],
  combined: [
    {
      name: "Late",
      formula: { op: "any", parts: ["gone", { op: "all", parts: ["Openers", "cost:0"] }] },
      missing: [{ tag: "gone", kind: "role", label: "gone" }],
    },
    { name: "Openers", formula: { op: "all", parts: ["ally", "type:attack"] }, missing: [] },
  ],
  formula_options: [
    ...TAGS.formula_options,
    { tag: "Late", kind: "combined", label: "Late" },
    { tag: "Openers", kind: "combined", label: "Openers" },
  ],
};

test("combined tags show their formula, their cards and a tag no card has", async () => {
  open({ "/api/decks/1/tags": COMBINED });
  const section = within(await screen.findByRole("region", { name: "Combined tags" }));
  expect(section.getByText("Openers", { selector: "p" })).toBeVisible();
  const box = await screen.findByRole("region", { name: "Combined tags" });
  expect(box).toHaveTextContent("ally AND attack");
  expect(box).toHaveTextContent("Red card (red), Other (yellow)");
  expect(box).toHaveTextContent("gone OR (Openers AND cost 0)");
  expect(box).toHaveTextContent("No card has the tag gone now.");
  expect(section.getByRole("button", { name: "Order of Late" })).toBeDisabled();
  // It is not listed a second time with the other tags.
  expect(screen.queryByRole("button", { name: /Openers · combined/ })).toBeNull();
  await userEvent.click(section.getByRole("button", { name: "Order of Openers" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByRole("button", { name: "Move Red card down" })).toBeEnabled();
});

test("a combined tag is built from tags and a group", async () => {
  const added = recorder();
  open({ "/api/decks/1/tags/combined": added.handler });
  await userEvent.click(await screen.findByRole("button", { name: "+ New combined tag" }));
  const dialog = within(await screen.findByRole("dialog"));
  const save = dialog.getByRole("button", { name: "Save" });
  const pick = async (box: string, tag: string) => {
    await userEvent.click(dialog.getByRole("combobox", { name: box }));
    await userEvent.click(await screen.findByRole("option", { name: tag }));
  };
  await userEvent.type(dialog.getByRole("textbox", { name: "Name" }), "Starters");
  expect(save).toBeDisabled();
  await pick("Add a tag", "attack");
  expect(save).toBeEnabled();
  await userEvent.click(dialog.getByRole("button", { name: "+ Group" }));
  expect(save).toBeDisabled(); // an empty group matches nothing
  await pick("Add a tag to the group", "ally");
  await pick("Add a tag to the group", "cost 0");
  expect(dialog.getByRole("region", { name: "Formula" })).toHaveTextContent(
    "attack AND (ally OR cost 0)",
  );
  await userEvent.click(save);
  const formula = { op: "all", parts: ["type:attack", { op: "any", parts: ["ally", "cost:0"] }] };
  await waitFor(() => expect(added.seen).toEqual([{ name: "Starters", formula }]));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

test("tags are typed one after the other; two equal groups can't be saved", async () => {
  open();
  await userEvent.click(await screen.findByRole("button", { name: "+ New combined tag" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.type(dialog.getByRole("textbox", { name: "Name" }), "X");
  const add = dialog.getByRole("combobox", { name: "Add a tag" });
  await userEvent.type(add, "att");
  await userEvent.click(await screen.findByRole("option", { name: "attack" }));
  expect(add).toHaveValue("");
  await userEvent.type(add, "all");
  await userEvent.click(await screen.findByRole("option", { name: "ally" }));
  expect(dialog.getByRole("region", { name: "Formula" })).toHaveTextContent("attack AND ally");
  for (const at of [0, 1]) {
    await userEvent.click(dialog.getByRole("button", { name: "+ Group" }));
    const box = dialog.getAllByRole("combobox", { name: "Add a tag to the group" })[at];
    await userEvent.click(box as HTMLElement);
    await userEvent.click(await screen.findByRole("option", { name: "cost 0" }));
  }
  expect(dialog.getByText(/Two groups are the same/)).toBeVisible();
  expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
});

test("a save that ends late doesn't close the next dialog", async () => {
  let finish = () => {};
  const waiting = new Promise<Response>((resolve) => {
    finish = () => resolve(noContent());
  });
  let lists = 0;
  open({
    "/api/decks/1/tags": () => {
      lists += 1;
      return json(COMBINED);
    },
    "/api/decks/1/tags/combined": () => waiting,
  });
  await userEvent.click(await screen.findByRole("button", { name: "Edit Openers" }));
  const first = within(await screen.findByRole("dialog"));
  await userEvent.click(first.getByRole("button", { name: "Save" }));
  await userEvent.click(first.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await userEvent.click(screen.getByRole("button", { name: "+ New combined tag" }));
  const name = within(await screen.findByRole("dialog")).getByRole("textbox", { name: "Name" });
  await userEvent.type(name, "Next");
  finish();
  await waitFor(() => expect(lists).toBe(2));
  // The list is there again, so the first save is over.
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(name).toBeVisible();
  expect(name).toHaveValue("Next");
});

test("a combined tag is renamed and its formula changed, a gone tag kept", async () => {
  const edited = recorder();
  open({ "/api/decks/1/tags": COMBINED, "/api/decks/1/tags/combined": edited.handler });
  await userEvent.click(await screen.findByRole("button", { name: "Edit Late" }));
  const dialog = within(await screen.findByRole("dialog"));
  const name = dialog.getByRole("textbox", { name: "Name" });
  await userEvent.clear(name);
  await userEvent.type(name, "Later");
  // The tag can't be picked for itself, nor one that is in the list already.
  await userEvent.click(dialog.getByRole("combobox", { name: "Add a tag" }));
  await screen.findByRole("option", { name: "attack" });
  expect(screen.queryByRole("option", { name: "Late" })).toBeNull();
  expect(screen.queryByRole("option", { name: "gone" })).toBeNull();
  await userEvent.keyboard("{Escape}");
  await userEvent.click(dialog.getByRole("button", { name: "Remove cost 0" }));
  await userEvent.click(dialog.getAllByRole("radio", { name: "all of" })[0] as HTMLElement);
  await userEvent.click(dialog.getByRole("button", { name: "Save" }));
  const formula = { op: "all", parts: ["gone", { op: "all", parts: ["Openers"] }] };
  await waitFor(() => expect(edited.seen).toEqual([{ name: "Late", new_name: "Later", formula }]));
});

test("a refused delete says why and keeps the dialog", async () => {
  const asked: string[] = [];
  open({
    "/api/decks/1/tags": COMBINED,
    "/api/decks/1/tags/combined": (request: Request) => {
      asked.push(`${request.method} ${new URL(request.url).searchParams.get("name")}`);
      return json({ error: { code: "refused", message: "Used by the formula of Late" } }, 422);
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Edit Openers" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(dialog.getByRole("button", { name: "Delete" }));
  expect(await dialog.findByRole("alert")).toHaveTextContent("Used by the formula of Late");
  expect(asked).toEqual(["DELETE Openers"]);
});

test("deck settings: rename, the link shown read only, delete asks first", async () => {
  const rename = recorder();
  open({ "/api/decks/1/name": rename.handler });
  await userEvent.click(await screen.findByRole("button", { name: "Deck settings" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByText(/none \(an export/)).toBeVisible();
  const name = dialog.getByRole("textbox", { name: "Name" });
  await userEvent.clear(name);
  await userEvent.type(name, "Mine");
  await userEvent.click(dialog.getByRole("button", { name: "Rename" }));
  await waitFor(() => expect(rename.seen).toEqual([{ name: "Mine" }]));
  expect(dialog.queryByRole("button", { name: "Delete deck" })).toBeNull();
  await userEvent.click(dialog.getByRole("button", { name: "Delete deck…" }));
  expect(dialog.getByRole("button", { name: "Delete deck" })).toBeVisible();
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

test("equipment shows its icon, cards their pitch", async () => {
  open();
  const equipment = within(await screen.findByRole("region", { name: "Equipment" }));
  expect(await equipment.findByRole("img", { name: "head" })).toBeVisible();
  const list = within(screen.getByRole("list", { name: "Cards" }));
  expect(list.queryByRole("img")).toBeNull();
});

test("a stale save drops the draft, shows why, and the message goes with the next action", async () => {
  const move = recorder(moved());
  open({
    "/api/decks/1/edit/moves": move.handler,
    "/api/decks/1/edit/save": json(
      { error: { code: "deck_changed", message: "The deck changed: reload it." } },
      422,
    ),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  await userEvent.click(await screen.findByRole("button", { name: "Save" }));
  expect(await screen.findByText("The deck changed: reload it.")).toBeVisible();
  await waitFor(expectUnchanged);
  expect(await screen.findByText("3 / 0")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Move Red card to sideboard" }));
  await waitFor(() => expect(screen.queryByText("The deck changed: reload it.")).toBeNull());
});

test("a deck that drops unreadable cards saves without a draft", async () => {
  const save = recorder({ message: "Saved Fang aggro.", pending: false, version_added: true });
  open({
    "/api/decks/1/edit": {
      ...editPage(),
      can_save: true,
      left_out: ["Gone card: will be dropped on save, it is not in the card data."],
    },
    "/api/decks/1/edit/save": save.handler,
  });
  await userEvent.click(await screen.findByRole("button", { name: "Save" }));
  await waitFor(() => expect(save.seen).toEqual([{ draft: null }]));
});

test("two quick tag removals are sent one after the other", async () => {
  const roles = recorder(
    () => new Promise<Response>((done) => setTimeout(() => done(noContent()), 150)),
  );
  open({
    "/api/decks/1/tags": {
      ...TAGS,
      rows: [{ ...TAGS.rows[0], roles: ["ally", "defense"] }, ...TAGS.rows.slice(1)],
    },
    "/api/decks/1/tags/roles": roles.handler,
  });
  await userEvent.click(
    await screen.findByRole("button", { name: "Remove tag ally from Red card" }),
  );
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Remove tag defense from Red card" })).toBeDisabled(),
  );
  expect(roles.seen).toHaveLength(1);
  const second = screen.getByRole("button", { name: "Remove tag defense from Red card" });
  await waitFor(() => expect(second).toBeEnabled());
  await userEvent.click(second);
  await waitFor(() => expect(roles.seen).toHaveLength(2));
});

test("the counts are shown once and follow a move", async () => {
  const metrics = [{ label: "Main Cards", value: 65, caption: "59 deck cards + 6 equipment" }];
  open({
    "/api/decks/1/edit": { ...editPage(), metrics: DECK.metrics },
    "/api/decks/1/edit/moves": { ...moved(), metrics },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  expect(await screen.findByText("65")).toBeVisible();
  expect(screen.getAllByText("Main Cards")).toHaveLength(1);
  expect(screen.queryByText("66")).toBeNull();
});

/** Open the Deck tab and move one card, so that the edit is unsaved. */
async function openMoved(extra: Record<string, unknown> = {}, edit: EditOut = moved()) {
  const view = open({ "/api/decks/1/edit/moves": edit, ...extra });
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  await screen.findByText("2 / 1");
  return view;
}

const leave = () => userEvent.click(screen.getByRole("link", { name: "Matchups" }));
const question = () => screen.findByRole("dialog", { name: "Unsaved changes" });
const choose = async (name: "Save" | "Discard" | "Stay") =>
  userEvent.click(within(await question()).getByRole("button", { name }));
const SAVED = { message: "Saved.", pending: false, version_added: true };

test("leaving with unsaved changes asks; Stay keeps the edit", async () => {
  const { history } = await openMoved();
  await leave();
  await choose("Stay");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(history.location.pathname).toBe("/decks/1/deck");
  expect(screen.getByText("2 / 1")).toBeVisible();
});

test("Discard leaves and drops the draft", async () => {
  const cancel = recorder();
  const { history } = await openMoved({ "/api/edits": cancel.handler });
  await leave();
  await choose("Discard");
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
  expect(cancel.seen).toHaveLength(1);
});

test("Save saves and leaves", async () => {
  const save = recorder(() => json(SAVED));
  const { history } = await openMoved({ "/api/decks/1/edit/save": save.handler });
  await leave();
  await choose("Save");
  await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
  expect(save.seen).toEqual([{ draft: "d1" }]);
});

test("a Save that needs a pick stays and says why", async () => {
  const { history } = await openMoved({}, { ...moved(), can_save: false, missing: ["hands"] });
  await leave();
  await choose("Save");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(history.location.pathname).toBe("/decks/1/deck");
  expect(screen.getByText("Pick hands to save.")).toBeVisible();
});

test("a refused Save stays with the error", async () => {
  const { history } = await openMoved({
    "/api/decks/1/edit/save": () => json({ error: { code: "refused", message: "No." } }, 422),
  });
  await leave();
  await choose("Save");
  expect(await screen.findByText("No.")).toBeVisible();
  expect(history.location.pathname).toBe("/decks/1/deck");
});

test("Back and Decks ask too", async () => {
  window.history.replaceState(null, "", "/decks/1/matchups");
  const history = createBrowserHistory();
  const answers = { ...ANSWERS, "/api/decks/1/edit/moves": moved() };
  openApp("/decks/1/matchups", answers, history);
  await userEvent.click(await screen.findByRole("link", { name: "Deck" }));
  await userEvent.click(await screen.findByRole("button", { name: "Move Red card to sideboard" }));
  await screen.findByText("2 / 1");
  history.back();
  await choose("Stay");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await userEvent.click(screen.getByRole("link", { name: "Decks" }));
  expect(await question()).toBeVisible();
  expect(history.location.pathname).toBe("/decks/1/deck");
});

test("Update from Fabrary asks first", async () => {
  await openMoved({ "/api/edits": noContent });
  const update = screen.getByRole("button", { name: "Update from Fabrary" });
  await userEvent.click(update);
  await choose("Stay");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await userEvent.click(update);
  await choose("Discard");
  expect(await screen.findByRole("dialog", { name: /Update/ })).toBeVisible();
});

test("a Save that waits for review is not followed by the update", async () => {
  await openMoved({ "/api/decks/1/edit/save": { ...SAVED, pending: true } });
  await userEvent.click(screen.getByRole("button", { name: "Update from Fabrary" }));
  await choose("Save");
  expect(await screen.findByText("Saved.")).toBeVisible();
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});

test("closing the page warns only while changes are unsaved", async () => {
  const warns = () => !fireEvent(window, new Event("beforeunload", { cancelable: true }));
  open({ "/api/decks/1/edit/moves": moved() });
  const move = await screen.findByRole("button", { name: "Move Red card to sideboard" });
  expect(warns()).toBe(false);
  await userEvent.click(move);
  await screen.findByText("2 / 1");
  expect(warns()).toBe(true);
});

test("switching decks on the Deck tab starts from the other deck's saved deck", async () => {
  const asked: string[] = [];
  const { history } = open({
    // A draft that is not dirty: nothing asks on the way out.
    "/api/decks/1/edit/moves": { ...moved(), dirty: false },
    "/api/decks/2": { ...DECK, deck_id: 2, name: "Blitz Ira" },
    "/api/decks/2/edit": (request: Request) => {
      asked.push(new URL(request.url).search);
      return editPage(2);
    },
  });
  const move = () => screen.findByRole("button", { name: "Move Red card to sideboard" });
  // Only a deck seen before opens without remounting the screen.
  await move();
  history.push("/decks/2/deck");
  await waitFor(() => expect(asked).toHaveLength(1));
  await screen.findByText("3 / 0");
  history.push("/decks/1/deck");
  await screen.findByRole("heading", { name: "Fang aggro" });
  await userEvent.click(await move());
  await screen.findByText("2 / 1");
  history.push("/decks/2/deck");
  await waitFor(() => expect(asked).toHaveLength(2));
  expect(asked).toEqual(["", ""]);
});

test("switching to another deck asks too", async () => {
  const { history } = await openMoved();
  history.push("/decks/2/deck");
  await choose("Stay");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(history.location.pathname).toBe("/decks/1/deck");
});

test("Back doesn't open a deck deleted in its settings", async () => {
  let deleted = false;
  const { history } = open({
    "/api/decks/1": (request: Request) => {
      if (request.method === "DELETE") {
        deleted = true;
        return new Response(null, { status: 204 });
      }
      return deleted ? undefined : ANSWERS["/api/decks/1"];
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Deck settings" }));
  await userEvent.click(await screen.findByRole("button", { name: "Delete deck…" }));
  await userEvent.click(screen.getByRole("button", { name: "Delete deck" }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks"));
  await screen.findByText("2 decks");
  history.back();
  expect(await screen.findByText("No such deck.")).toBeVisible();
});

test("a later change of the deck settings clears the error of an earlier one", async () => {
  open({
    "/api/decks/1/name": () =>
      Response.json({ error: { code: "refused", message: "Name taken." } }, { status: 422 }),
    "/api/decks/1/turn-order": {},
  });
  await userEvent.click(await screen.findByRole("button", { name: "Deck settings" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.type(dialog.getByRole("textbox", { name: "Name" }), "!");
  await userEvent.click(dialog.getByRole("button", { name: "Rename" }));
  expect(await dialog.findByText("Name taken.")).toBeVisible();
  await userEvent.click(dialog.getByRole("combobox", { name: "Turn order by default" }));
  await userEvent.click(await screen.findByRole("option", { name: "Go second" }));
  await waitFor(() => expect(dialog.queryByText("Name taken.")).toBeNull());
  expect(dialog.getByRole("button", { name: "Close" })).toBeVisible();
});
