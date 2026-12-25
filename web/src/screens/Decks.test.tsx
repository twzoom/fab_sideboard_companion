import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { ANSWERS, deckPage, FANG, IRA, openApp } from "../testing/app";

test("lists the decks", async () => {
  openApp("/decks");
  expect(await screen.findByText("2 decks")).toBeVisible();
  expect(screen.getByText("Fang, Dracai of Blades, Classic Constructed")).toBeVisible();
  expect(screen.getByText("Ira, Crimson Haze, Silver Age")).toBeVisible();
  expect(screen.getAllByText("Update to review")).toHaveLength(1);
});

test("a deck's name opens its matchups", async () => {
  const { history } = openApp("/decks");
  await userEvent.click(await screen.findByRole("link", { name: /Blitz Ira/ }));
  await waitFor(() => expect(history.location.pathname).toBe("/decks/2/matchups"));
});

test("a first visit is the drop area", async () => {
  openApp("/decks", { ...ANSWERS, "/api/decks": [] });
  expect(
    await screen.findByRole("button", { name: /Drop a registration PDF.*card list.*or both/ }),
  ).toBeVisible();
  expect(screen.getByText("Up to 2 MB each")).toBeVisible();
  expect(screen.getByText(/PDF includes matchups and notes/)).toBeVisible();
  expect(screen.getByText("Welcome")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Import" })).toBeNull();
});

test("players can jump to the new deck picker or find the update instructions", async () => {
  openApp("/decks");
  await userEvent.click(await screen.findByRole("button", { name: "Import new deck" }));
  expect(screen.getByRole("button", { name: /Choose files/ })).toHaveFocus();
  expect(screen.getByText("Update from Fabrary")).toBeVisible();
  expect(screen.getByText("Import creates a new deck")).toBeVisible();
});

test("deleting a deck asks first", async () => {
  let deleted = false;
  openApp("/decks", {
    ...ANSWERS,
    "/api/decks": (request: Request) =>
      request.method === "GET" ? (deleted ? [IRA] : [FANG, IRA]) : undefined,
    "/api/decks/1": (request: Request) => {
      if (request.method !== "DELETE") return deckPage(FANG);
      deleted = true;
      return new Response(null, { status: 204 });
    },
  });
  await userEvent.click(
    (await screen.findAllByRole("button", { name: "Delete" }))[0] as HTMLElement,
  );
  expect(deleted).toBe(false);
  expect(await screen.findByText("Delete Fang aggro?")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Delete deck" }));
  await waitFor(() => expect(deleted).toBe(true));
  await waitFor(() => expect(screen.queryByText("Fang aggro")).toBeNull());
});

test("cancelling the question keeps the deck", async () => {
  openApp("/decks");
  await userEvent.click(
    (await screen.findAllByRole("button", { name: "Delete" }))[0] as HTMLElement,
  );
  await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  expect(screen.getByText("Fang aggro")).toBeVisible();
});

test("Back doesn't open a deck deleted from the list", async () => {
  let deleted = false;
  const { history } = openApp("/decks/1/matchups", {
    ...ANSWERS,
    "/api/decks/1": (request: Request) => {
      if (request.method === "DELETE") {
        deleted = true;
        return new Response(null, { status: 204 });
      }
      return deleted ? undefined : deckPage(FANG);
    },
  });
  await screen.findByRole("heading", { name: "Fang aggro" });
  history.push("/decks");
  await userEvent.click(
    (await screen.findAllByRole("button", { name: "Delete" }))[0] as HTMLElement,
  );
  await userEvent.click(await screen.findByRole("button", { name: "Delete deck" }));
  await waitFor(() => expect(deleted).toBe(true));
  history.back();
  expect(await screen.findByText("No such deck.")).toBeVisible();
  expect(screen.queryByRole("heading", { name: "Fang aggro" })).toBeNull();
});
