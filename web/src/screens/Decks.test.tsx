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
  expect(await screen.findByText("Drop your Fabrary registration PDF here")).toBeVisible();
  expect(screen.getByText("Welcome")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Import" })).toBeNull();
});

test("with decks the drop area comes below them", async () => {
  openApp("/decks");
  expect(await screen.findByText("Drop a PDF here to add another deck")).toBeVisible();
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
