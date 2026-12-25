import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { ANSWERS, openApp, STATUS } from "../testing/app";

const MISSING = {
  code: "card_data",
  title: "The card data can't be loaded.",
  message: "No card data.",
  hint: "Run the fetch.",
  backup: null,
  missing: true,
};

const SLOW = { timeout: 4000 };
const IDLE = { running: false, job: null, stage: null, step: null, total: null };

describe("the first start", () => {
  test("fetches the card data with its progress, then opens the app", async () => {
    let fetched = false;
    openApp("/decks", {
      ...ANSWERS,
      "/api/status": () => ({ ...STATUS, problem: fetched ? null : MISSING }),
      "/api/card-data/update": () => {
        fetched = true;
        return { status: "updated", version: "vault-new", message: "" };
      },
      "/api/card-data/progress": IDLE,
    });
    expect(await screen.findByRole("heading", { name: "Getting the card data" })).toBeVisible();
    expect(await screen.findByRole("heading", { name: "Decks" })).toBeVisible();
  });

  test("a failed download says why and tries again", async () => {
    let tries = 0;
    openApp("/decks", {
      ...ANSWERS,
      "/api/status": () => ({ ...STATUS, problem: tries > 1 ? null : MISSING }),
      "/api/card-data/update": () => {
        tries += 1;
        return tries === 1
          ? { status: "failed", version: "", message: "The vault refused the request." }
          : { status: "updated", version: "vault-new", message: "" };
      },
      "/api/card-data/progress": IDLE,
    });
    expect(await screen.findByText("The vault refused the request.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Decks" })).toBeVisible();
    expect(tries).toBe(2);
  });

  test("a download already running is watched, not started again", async () => {
    let posts = 0;
    let running = true;
    openApp("/decks", {
      ...ANSWERS,
      "/api/status": () => ({ ...STATUS, problem: running ? MISSING : null }),
      "/api/card-data/update": () => {
        posts += 1;
        return { status: "updated", version: "vault-new", message: "" };
      },
      "/api/card-data/progress": () => {
        const answer = { ...IDLE, running, job: running ? "card_data" : null };
        running = false;
        return answer;
      },
    });
    expect(await screen.findByRole("status")).toBeVisible();
    expect(await screen.findByRole("heading", { name: "Decks" }, SLOW)).toBeVisible();
    expect(posts).toBe(0);
  });

  test("a watched download that fails says so and offers a new try", async () => {
    let posts = 0;
    let polls = 0;
    openApp("/decks", {
      ...ANSWERS,
      "/api/status": () => ({ ...STATUS, problem: posts > 0 ? null : MISSING }),
      "/api/card-data/update": () => {
        posts += 1;
        return { status: "updated", version: "vault-new", message: "" };
      },
      "/api/card-data/progress": () => {
        polls += 1;
        return { ...IDLE, running: polls === 1 };
      },
    });
    expect(await screen.findByRole("status")).toBeVisible();
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }, SLOW));
    expect(await screen.findByRole("heading", { name: "Decks" })).toBeVisible();
    expect(posts).toBe(1);
  });
});
