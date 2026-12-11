import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { ANSWERS, openApp } from "../testing/app";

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

test("an empty library says what to do", async () => {
  openApp("/decks", { ...ANSWERS, "/api/decks": [] });
  expect(await screen.findByText(/No decks yet/)).toBeVisible();
});
