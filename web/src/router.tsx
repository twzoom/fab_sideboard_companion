import {
  createRootRoute,
  createRoute,
  createRouter,
  type RouterHistory,
  redirect,
} from "@tanstack/react-router";
import type { ImportedOut, PlanKind, UpdatedOut } from "./client/types.gen";
import { DeckFrame } from "./frame/DeckFrame";
import { Frame } from "./frame/Frame";
import { Deck } from "./screens/Deck";
import { Decks } from "./screens/Decks";
import { Matchups } from "./screens/Matchups";
import { MatchupsAll } from "./screens/MatchupsAll";
import { NotFound } from "./screens/NotFound";
import { Print } from "./screens/Print";
import { Review } from "./screens/Review";
import { SharedRules } from "./screens/SharedRules";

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

/** The open plan of the Matchups tab, in the address so a reload and back keep it. */
export interface MatchupsSearch {
  hero?: string;
  kind?: PlanKind;
  name?: string;
}

const KINDS = new Set<string>(["plain", "first", "second", "custom"]);

function text(value: unknown): string | undefined {
  return typeof value === "string" && value !== "" ? value : undefined;
}

const matchups = createRoute({
  getParentRoute: () => deck,
  path: "/matchups",
  component: Matchups,
  validateSearch: (search: Record<string, unknown>): MatchupsSearch => {
    const kind = text(search.kind);
    return {
      hero: text(search.hero),
      kind: kind !== undefined && KINDS.has(kind) ? (kind as PlanKind) : undefined,
      name: text(search.name),
    };
  },
});

const matchupsAll = createRoute({
  getParentRoute: () => deck,
  path: "/matchups/all",
  component: MatchupsAll,
  validateSearch: (): MatchupsSearch => ({}),
});

const matchupsRules = createRoute({
  getParentRoute: () => deck,
  path: "/matchups/rules",
  component: SharedRules,
  validateSearch: (): MatchupsSearch => ({}),
});

/** "Export PDF" elsewhere opens the Print tab with the download asked for. */
export interface PrintSearch {
  download?: true;
}

const print = createRoute({
  getParentRoute: () => deck,
  path: "/print",
  component: Print,
  validateSearch: (search: Record<string, unknown>): PrintSearch => ({
    download: search.download === true || search.download === "true" ? true : undefined,
  }),
});

/** The pending change review of an update; there only while the deck has one. */
const review = createRoute({
  getParentRoute: () => deck,
  path: "/review",
  component: Review,
});
const routeTree = root.addChildren([
  home,
  decks,
  deck.addChildren([deckHome, deckTab, matchups, matchupsAll, matchupsRules, print, review]),
]);

export function createAppRouter(history?: RouterHistory) {
  return createRouter({ routeTree, history });
}

export type AppRouter = ReturnType<typeof createAppRouter>;

declare module "@tanstack/react-router" {
  /** What a page is opened with: the import or update that was just made. */
  interface HistoryState {
    imported?: ImportedOut;
    updated?: UpdatedOut;
  }

  interface Register {
    router: AppRouter;
  }
}
