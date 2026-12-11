import {
  createRootRoute,
  createRoute,
  createRouter,
  type RouterHistory,
  redirect,
} from "@tanstack/react-router";
import type { ImportedOut } from "./client/types.gen";
import { DeckFrame } from "./frame/DeckFrame";
import { Frame } from "./frame/Frame";
import { ComingSoon } from "./screens/ComingSoon";
import { Deck } from "./screens/Deck";
import { Decks } from "./screens/Decks";
import { Matchups } from "./screens/Matchups";
import { NotFound } from "./screens/NotFound";

const root = createRootRoute({ component: Frame, notFoundComponent: NotFound });

const home = createRoute({
  getParentRoute: () => root,
  path: "/",
  beforeLoad: () => {
    throw redirect({ to: "/decks", replace: true });
  },
});

const decks = createRoute({ getParentRoute: () => root, path: "/decks", component: Decks });

const deck = createRoute({
  getParentRoute: () => root,
  path: "/decks/$deckId",
  component: DeckFrame,
});

const deckHome = createRoute({
  getParentRoute: () => deck,
  path: "/",
  beforeLoad: ({ params }) => {
    throw redirect({ to: "/decks/$deckId/deck", params, replace: true });
  },
});

const deckTab = createRoute({
  getParentRoute: () => deck,
  path: "/deck",
  component: Deck,
});

const matchups = createRoute({
  getParentRoute: () => deck,
  path: "/matchups",
  component: Matchups,
});

const print = createRoute({
  getParentRoute: () => deck,
  path: "/print",
  component: () => <ComingSoon what="Printing" />,
});

const routeTree = root.addChildren([
  home,
  decks,
  deck.addChildren([deckHome, deckTab, matchups, print]),
]);

export function createAppRouter(history?: RouterHistory) {
  return createRouter({ routeTree, history });
}

export type AppRouter = ReturnType<typeof createAppRouter>;

declare module "@tanstack/react-router" {
  /** What a page is opened with: the import a deck was just made by. */
  interface HistoryState {
    imported?: ImportedOut;
  }

  interface Register {
    router: AppRouter;
  }
}
