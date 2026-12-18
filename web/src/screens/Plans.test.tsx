import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import type { MatchupOut, MatchupsOut, PlanOut } from "../client/types.gen";
import { ANSWERS, openApp } from "../testing/app";
import { page, plan, tab } from "../testing/matchups";

const json = (body: unknown, status = 200) => Response.json(body, { status });
const refused = (message: string) => json({ error: { code: "refused", message } }, 422);

const FIRST = plan("Dorinthea", "first");
const CUSTOM = plan("Dorinthea", "custom", "Fatigue");

interface Seen {
  path: string;
  method: string;
  body: unknown;
  query: string;
}

/** The API of the plan actions; `extra` overrides answers by path, `seen` records every write. */
function api(
  list: MatchupsOut = tab(),
  extra: Record<string, unknown> = {},
  plans: PlanOut[] = [plan("Dorinthea")],
) {
  const seen: Seen[] = [];
  const note = async (request: Request) => {
    const url = new URL(request.url);
    const hasBody = request.method === "POST" || request.method === "PUT";
    const body = hasBody ? await request.clone().json() : null;
    if (request.method !== "GET") {
      seen.push({ path: url.pathname, method: request.method, body, query: url.search });
    }
    return body;
  };
  const answers: Record<string, unknown> = {
    ...ANSWERS,
    "/api/decks/1/matchups": list,
    "/api/decks/1/matchup": async (request: Request) => {
      await note(request);
      if (request.method === "DELETE") return tab();
      const hero = new URL(request.url).searchParams.get("hero") ?? "";
      const kind = (new URL(request.url).searchParams.get("kind") ?? "plain") as PlanOut["kind"];
      const name = new URL(request.url).searchParams.get("name") ?? "";
      return page(hero, { plan: plan(hero, kind, name), plans });
    },
    "/api/decks/1/matchup/variant-options": {
      label: "Dorinthea",
      kinds: ["first", "second", "custom"],
      rules: [{ id: "r1", title: "Take out Sigil" }],
    },
    "/api/decks/1/matchup/delete-dialog": {
      title: "Delete Dorinthea — Going first?",
      text: "Its note and settings are removed. This can't be undone.",
      confirm: "Delete plan",
    },
    ...extra,
  };
  return { seen, answers, note };
}

function open(answers: Record<string, unknown>, path = "/decks/1/matchups?hero=Dorinthea") {
  return openApp(path, answers);
}

const created = (made: PlanOut): MatchupOut => page(made.hero, { plan: made });

test("adds a plan through the dialog and opens it", async () => {
  const { answers, seen, note } = api();
  const { history } = open({
    ...answers,
    "/api/decks/1/matchup/variant": async (request: Request) => {
      await note(request);
      return created(FIRST);
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Add plan" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText("Take out Sigil")).toBeVisible();
  await userEvent.click(dialog.getByRole("checkbox", { name: "Take out Sigil" }));
  await userEvent.click(dialog.getByRole("button", { name: "Create" }));
  await waitFor(() => expect(history.location.search).toContain("kind=first"));
  expect(seen.find((call) => call.path.endsWith("/variant"))?.body).toEqual({
    plan: FIRST,
    use_rules: [],
  });
});

test("a refused plan name stays in the dialog with the reason", async () => {
  const { answers } = api();
  open({
    ...answers,
    "/api/decks/1/matchup/variant": refused("Dorinthea has a plan called Fatigue."),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Add plan" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(await dialog.findByRole("radio", { name: "Custom" }));
  const name = dialog.getByRole("textbox", { name: "Plan name" });
  expect(name).toHaveAttribute("maxlength", "40");
  expect(dialog.getByRole("button", { name: "Create" })).toBeDisabled();
  await userEvent.type(name, "Fatigue");
  await userEvent.click(dialog.getByRole("button", { name: "Create" }));
  expect(await dialog.findByRole("alert")).toHaveTextContent("has a plan called Fatigue");
});

test("a target page offers a new plan too", async () => {
  const { answers } = api(tab(), {}, [plan("@tag:Wall")]);
  open(answers, "/decks/1/matchups?hero=%40tag%3AWall");
  await userEvent.click(await screen.findByRole("button", { name: "Add plan" }));
  expect(await screen.findByRole("dialog")).toBeVisible();
});

test("renames a custom plan and follows it", async () => {
  const { answers, seen, note } = api(tab(), {}, [plan("Dorinthea"), CUSTOM]);
  const { history } = open(
    {
      ...answers,
      "/api/decks/1/matchup/variant-name": async (request: Request) => {
        await note(request);
        return created(plan("Dorinthea", "custom", "Slow"));
      },
    },
    "/decks/1/matchups?hero=Dorinthea&kind=custom&name=Fatigue",
  );
  await userEvent.click(await screen.findByRole("button", { name: "Plan actions" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: "Rename plan" }));
  const dialog = within(await screen.findByRole("dialog"));
  const name = dialog.getByRole("textbox", { name: "Plan name" });
  await userEvent.clear(name);
  await userEvent.type(name, "Slow");
  await userEvent.click(dialog.getByRole("button", { name: "Rename" }));
  await waitFor(() => expect(history.location.search).toContain("name=Slow"));
  expect(seen.find((call) => call.path.endsWith("/variant-name"))?.body).toEqual({
    plan: CUSTOM,
    name: "Slow",
  });
});

test("only a custom plan can be renamed", async () => {
  const { answers } = api();
  open(answers);
  await userEvent.click(await screen.findByRole("button", { name: "Plan actions" }));
  expect(await screen.findByRole("menuitem", { name: "Delete plan…" })).toBeVisible();
  expect(screen.queryByRole("menuitem", { name: "Rename plan" })).toBeNull();
});

test("delete says what goes with the plan, then opens another plan of the hero", async () => {
  const { answers, seen } = api(tab(), {}, [plan("Dorinthea"), FIRST]);
  const { history } = open(answers, "/decks/1/matchups?hero=Dorinthea&kind=first");
  await userEvent.click(await screen.findByRole("button", { name: "Plan actions" }));
  await userEvent.click(await screen.findByRole("menuitem", { name: "Delete plan…" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(await dialog.findByText(/Its note and settings are removed/)).toBeVisible();
  await userEvent.click(dialog.getByRole("button", { name: "Delete plan" }));
  await waitFor(() => expect(history.location.search).not.toContain("kind=first"));
  const call = seen.find((each) => each.method === "DELETE");
  expect(call?.query).toContain("kind=first");
});

test("Add plan on a Not started hero makes only the chosen plan", async () => {
  const { answers, seen, note } = api();
  const { history } = open({
    ...answers,
    "/api/decks/1/matchup/variant": async (request: Request) => {
      await note(request);
      return created(plan("Azalea", "second"));
    },
    "/api/decks/1/matchup/variant-options": {
      label: "Azalea",
      kinds: ["plain", "first", "second", "custom"],
      rules: [],
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Not started (2)" }));
  await userEvent.click(await screen.findByRole("button", { name: "Add plan for Azalea" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(await dialog.findByRole("radio", { name: "Going second" }));
  expect(dialog.queryByText("Use these rules?")).toBeNull();
  await userEvent.click(dialog.getByRole("button", { name: "Create" }));
  await waitFor(() => expect(history.location.search).toContain("hero=Azalea&kind=second"));
  expect(seen.find((call) => call.path.endsWith("/variant"))?.body).toEqual({
    plan: plan("Azalea", "second"),
    use_rules: [],
  });
});

test("a class or tag matchup is made from its dialog", async () => {
  const { answers, seen, note } = api();
  const { history } = open({
    ...answers,
    "/api/decks/1/matchups/targets": [
      {
        name: "@tag:Wall",
        label: "Wall (tag)",
        heroes: ["Azalea"],
        covers: "Covers 1 hero: Azalea",
      },
      {
        name: "@class:guardian",
        label: "Guardian (class)",
        heroes: [],
        covers: "Covers no hero yet.",
      },
    ],
    "/api/decks/1/matchups/target": async (request: Request) => {
      await note(request);
      return created(plan("@tag:Wall"));
    },
  });
  await userEvent.click(await screen.findByRole("button", { name: "New class/tag matchup…" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByRole("button", { name: "Create" })).toBeDisabled();
  await userEvent.click(
    await dialog.findByRole("combobox", { name: "Class, talent or opponent tag" }),
  );
  await userEvent.click(await screen.findByRole("option", { name: "Wall (tag)" }));
  expect(dialog.getByText("Covers 1 hero: Azalea")).toBeVisible();
  await userEvent.click(dialog.getByRole("button", { name: "Create" }));
  await waitFor(() => expect(history.location.search).toContain("hero=%40tag%3AWall"));
  expect(seen.find((call) => call.path.endsWith("/target"))?.body).toEqual({ name: "@tag:Wall" });
});

test("a taken target is refused with the reason", async () => {
  const { answers } = api();
  open({
    ...answers,
    "/api/decks/1/matchups/targets": [
      { name: "@tag:Wall", label: "Wall (tag)", heroes: [], covers: "Covers no hero yet." },
    ],
    "/api/decks/1/matchups/target": refused("Wall already has a matchup."),
  });
  await userEvent.click(await screen.findByRole("button", { name: "New class/tag matchup…" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(
    await dialog.findByRole("combobox", { name: "Class, talent or opponent tag" }),
  );
  await userEvent.click(await screen.findByRole("option", { name: "Wall (tag)" }));
  await userEvent.click(dialog.getByRole("button", { name: "Create" }));
  expect(await dialog.findByRole("alert")).toHaveTextContent("already has a matchup");
});

const sections = () =>
  tab({
    unreleased: [{ hero: "Kano", label: "Kano", release_date: "2027-01-15", traits: [] }],
    covered: [{ hero: "Levia", label: "Levia", by: "Wall, Guardian", traits: [] }],
    archived: [
      { plan: plan("Katsu"), label: "Katsu", reason: "not legal in Blitz", traits: [] },
      {
        plan: plan("Oldhim", "first"),
        label: "Oldhim — Going first",
        reason: "banned",
        traits: [],
      },
    ],
  });

test("Not started, Unreleased, Covered and Archived start closed and open on a click", async () => {
  const { answers } = api(sections());
  open(answers);
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  for (const title of ["Not started (2)", "Unreleased (1)", "Covered (1)", "Archived (2)"]) {
    const toggle = await list.findByRole("button", { name: title });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  }
  expect(list.queryByText("Katsu")).not.toBeVisible();
  await userEvent.click(list.getByRole("button", { name: "Covered (1)" }));
  expect(list.getByText("Covered by Wall, Guardian")).toBeVisible();
  await userEvent.click(list.getByRole("button", { name: "Unreleased (1)" }));
  expect(list.getByText("Out 2027-01-15")).toBeVisible();
  await userEvent.click(list.getByRole("button", { name: "Not started (2)" }));
  expect(list.getByText("Azalea")).toBeVisible();
  await userEvent.click(list.getByRole("button", { name: "Not started (2)" }));
  expect(list.getByText("Azalea")).not.toBeVisible();
});

test("empty sections are not listed", async () => {
  const { answers } = api(tab({ not_started: [] }));
  open(answers);
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  expect(await list.findByText("Dorinthea")).toBeVisible();
  for (const title of ["Not started", "Unreleased", "Covered", "Archived"]) {
    expect(list.queryByText(new RegExp(`^${title}`))).toBeNull();
  }
});

test("the search box finds heroes in every section", async () => {
  const { answers } = api(sections());
  open(answers);
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  await userEvent.type(await list.findByRole("textbox", { name: "Find a hero" }), "lev");
  expect(await list.findByRole("button", { name: "Covered (1)" })).toBeVisible();
  expect(list.getByText("Covered by Wall, Guardian")).toBeVisible();
  expect(list.queryByRole("button", { name: /Archived/ })).toBeNull();
  expect(list.queryByRole("button", { name: /Unreleased/ })).toBeNull();
});

test("Covered and Unreleased heroes can get their own matchup", async () => {
  const { answers, seen, note } = api(sections());
  open({
    ...answers,
    "/api/decks/1/matchups": async (request: Request) => {
      if (request.method === "GET") return sections();
      await note(request);
      return tab();
    },
  });
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  await userEvent.click(await list.findByRole("button", { name: "Covered (1)" }));
  await userEvent.click(list.getByRole("button", { name: "Create matchup" }));
  await waitFor(() => expect(seen[0]?.body).toEqual({ heroes: ["Levia"] }));
});

test("an archived plan opens read-only and cannot get a plan", async () => {
  const { answers } = api(sections());
  const { history } = open({
    ...answers,
    "/api/decks/1/matchup": (request: Request) => {
      const hero = new URL(request.url).searchParams.get("hero") ?? "";
      return page(hero, { plan: plan(hero), archived_reason: "not legal in Blitz" });
    },
  });
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  await userEvent.click(await list.findByRole("button", { name: "Archived (2)" }));
  await userEvent.click(list.getByRole("button", { name: "Open Katsu" }));
  await waitFor(() => expect(history.location.search).toContain("hero=Katsu"));
  expect(await screen.findByRole("button", { name: "Add plan" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Plan actions" })).toBeEnabled();
});

test("deleting an archived plan that is not open keeps the open one", async () => {
  const { answers, seen } = api(sections());
  const { history } = open(answers);
  const list = within(await screen.findByRole("complementary", { name: "Matchups" }));
  await userEvent.click(await list.findByRole("button", { name: "Archived (2)" }));
  await userEvent.click(list.getByRole("button", { name: "Delete Katsu" }));
  const dialog = within(await screen.findByRole("dialog"));
  await userEvent.click(await dialog.findByRole("button", { name: "Delete plan" }));
  await waitFor(() => expect(seen.some((call) => call.method === "DELETE")).toBe(true));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(history.location.search).toContain("hero=Dorinthea");
  expect(seen.find((call) => call.method === "DELETE")?.query).toContain("hero=Katsu");
});
