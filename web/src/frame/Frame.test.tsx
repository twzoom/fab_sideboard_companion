import { onlineManager } from "@tanstack/react-query";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test } from "vitest";
import { ANSWERS, openApp, STATUS } from "../testing/app";
import { COPY_DB_BANNER, TEST_DB_BANNER } from "./DatabaseBanner";

const PROBLEM = {
  code: "card_data",
  title: "The card data can't be loaded.",
  message: "It is missing.",
  hint: "Run the command.",
  missing: false,
};

async function tabs() {
  return within(await screen.findByRole("navigation", { name: "Deck pages" }));
}

describe("addresses", () => {
  test("the home page is the deck list", async () => {
    const { history } = openApp("/");
    expect(await screen.findByRole("heading", { name: "Decks" })).toBeVisible();
    expect(history.location.pathname).toBe("/decks");
  });

  test("a deck's own address opens its Deck tab", async () => {
    const { history } = openApp("/decks/1");
    await tabs();
    expect(history.location.pathname).toBe("/decks/1/deck");
  });

  test.each([
    ["deck", "Deck"],
    ["matchups", "Matchups"],
    ["print", "Print"],
  ])("a reload on /%s stays there", async (path, label) => {
    openApp(`/decks/1/${path}`);
    const links = (await tabs()).getAllByRole("link");
    const active = links.filter((link) => link.dataset.status === "active");
    expect(active.map((link) => link.textContent)).toEqual([label]);
  });

  test("back returns to the tab before", async () => {
    const { history } = openApp("/decks/1/deck");
    await userEvent.click((await tabs()).getByRole("link", { name: "Matchups" }));
    await waitFor(() => expect(history.location.pathname).toBe("/decks/1/matchups"));
    history.back();
    await waitFor(() => expect(history.location.pathname).toBe("/decks/1/deck"));
  });

  test.each(["/nope", "/decks/nope/deck", "/decks/0/deck", "/decks/1/nope"])(
    "%s is no page",
    async (path) => {
      openApp(path);
      expect(await screen.findByText("There is no such page.")).toBeVisible();
    },
  );
});

describe("the deck's frame", () => {
  test("the banner names the deck", async () => {
    openApp("/decks/1/deck");
    expect(await screen.findByRole("heading", { name: "Fang aggro" })).toBeVisible();
    expect(screen.getByText("Fang, Dracai of Blades, Classic Constructed")).toBeVisible();
    expect(screen.getByRole("img", { name: "0 pitch: 2, red: 3" })).toBeInTheDocument();
  });

  test("the banner holds the tabs and the deck's buttons", async () => {
    openApp("/decks/1/deck");
    const heading = await screen.findByRole("heading", { name: "Fang aggro" });
    const banner = heading.closest("header") as HTMLElement;
    expect(within(banner).getByRole("navigation", { name: "Deck pages" })).toBeVisible();
    expect(within(banner).getByRole("button", { name: "Update from Fabrary" })).toBeVisible();
    expect(within(banner).getByRole("button", { name: "Download PDF" })).toBeInTheDocument();
    expect(heading).toHaveAttribute("title", "Fang aggro");
  });

  test("switching decks keeps the tab", async () => {
    const { history } = openApp("/decks/1/matchups");
    await userEvent.click(await screen.findByRole("combobox", { name: "Switch deck" }));
    await userEvent.click(await screen.findByRole("option", { name: "Blitz Ira" }));
    expect(await screen.findByRole("heading", { name: "Blitz Ira" })).toBeVisible();
    expect(history.location.pathname).toBe("/decks/2/matchups");
  });

  test("a deck that is gone shows the API's message", async () => {
    openApp("/decks/99/deck");
    expect(await screen.findByText("No such deck.")).toBeVisible();
  });
});

describe("the app's state", () => {
  test("no banner on the user's own database", async () => {
    openApp("/decks");
    await screen.findByRole("heading", { name: "Decks" });
    expect(screen.queryByText(/database/)).toBeNull();
  });

  test.each([
    ["test", TEST_DB_BANNER],
    ["copy", COPY_DB_BANNER],
  ])("the %s database has a banner", async (database, banner) => {
    openApp("/decks", { ...ANSWERS, "/api/status": { ...STATUS, database, note: "Why." } });
    expect(await screen.findByText(banner)).toBeVisible();
    expect(screen.getByText(/Why\./)).toBeVisible();
  });

  test("a startup problem takes the place of the decks", async () => {
    openApp("/decks", {
      ...ANSWERS,
      "/api/status": { ...STATUS, database: "test", problem: PROBLEM },
    });
    const alert = within(await screen.findByRole("alert"));
    expect(alert.getByText(PROBLEM.title)).toBeVisible();
    expect(alert.getByText(PROBLEM.hint)).toBeVisible();
    expect(screen.getByText(TEST_DB_BANNER)).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Decks" })).toBeNull();
  });

  test("a stopped app says so", async () => {
    openApp("/decks", null);
    expect(await screen.findByText(/does not answer/)).toBeVisible();
  });

  test("the page is marked idle once loaded", async () => {
    openApp("/decks");
    await screen.findByRole("heading", { name: "Decks" });
    await waitFor(() => expect(document.documentElement.dataset.busy).toBe("false"));
  });
});

describe("offline", () => {
  afterEach(() => onlineManager.setOnline(true));

  test("a browser that is offline still reads from and writes to the local app", async () => {
    onlineManager.setOnline(false);
    let deleted = false;
    openApp("/decks", {
      ...ANSWERS,
      "/api/decks/1": () => {
        deleted = true;
        return new Response(null, { status: 204 });
      },
    });
    await userEvent.click(
      (await screen.findAllByRole("button", { name: "Delete" }))[0] as HTMLElement,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Delete deck" }));
    await waitFor(() => expect(deleted).toBe(true));
  });
});
