import { Alert, Button, Text, TextInput } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import { matchupsQueryKey } from "../client/@tanstack/react-query.gen";
import { archiveHeroes, createMatchups } from "../client/sdk.gen";
import type { MatchupRowOut, MatchupsOut } from "../client/types.gen";
import { Face } from "../frame/Banner";
import classes from "./Matchups.module.css";
import { type PlanRef, planRef, samePlan } from "./usePlanEdits";

/** What a row says under the name: what is wrong, how far from a full deck, or Ready. */
export function statusLine(row: MatchupRowOut, target: number): string {
  if (row.without_hero) return "Which hero is this?";
  if (row.status === "needs_attention") return row.reasons[0] ?? "Needs attention";
  if (row.deck_size < target) return `${target - row.deck_size} short of ${target}`;
  if (row.deck_size > target) return `${row.deck_size - target} over ${target}`;
  return "Ready";
}

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}

interface Props {
  deckId: number;
  tab: MatchupsOut;
  open: PlanRef | undefined;
}

/** The plans of the deck, then the heroes that have none; the whole column scrolls. */
export function MatchupList({ deckId, tab, open }: Props) {
  const [find, setFind] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const path = { deck_id: deckId };
  /** The open plan may have been archived or lost a hero to pick: fetch its page again. */
  const stalePages = () =>
    void queryClient.invalidateQueries({
      predicate: ({ queryKey }) => {
        const key = queryKey[0] as { _id?: string; path?: { deck_id?: number } } | undefined;
        return key?._id === "matchup" && key.path?.deck_id === deckId;
      },
    });
  const needle = find.trim().toLowerCase();
  const matches = (...texts: string[]) =>
    needle === "" || texts.some((text) => text.toLowerCase().includes(needle));
  const rows = tab.rows.filter((row) => matches(row.label, row.plan.hero));
  const notStarted = tab.not_started.filter((hero) => matches(hero.label, hero.hero));

  const create = useMutation({
    mutationFn: (heroes: string[]) =>
      createMatchups({ path, body: { heroes }, throwOnError: true }).then((a) => a.data),
    onMutate: () => setProblem(null),
    onError: (error) => setProblem(errorMessage(error)),
    onSuccess: (answer, heroes) => {
      stalePages();
      queryClient.setQueryData(matchupsQueryKey({ path }), answer);
      const made = answer.rows.find((row) => heroes.length === 1 && row.plan.hero === heroes[0]);
      if (made !== undefined) {
        void navigate({ to: ".", search: planRef(made.plan) });
      }
    },
  });
  const archive = useMutation({
    mutationFn: (heroes: string[]) =>
      archiveHeroes({ path, body: { heroes }, throwOnError: true }).then((a) => a.data),
    onMutate: () => setProblem(null),
    onError: (error) => {
      setProblem(errorMessage(error));
      void queryClient.invalidateQueries({ queryKey: matchupsQueryKey({ path }) });
    },
    onSuccess: (answer) => {
      stalePages();
      queryClient.setQueryData(matchupsQueryKey({ path }), answer);
    },
  });
  const offers = tab.archive_suggestions;
  const offered = offers.reduce((sum, offer) => sum + offer.plans, 0);

  return (
    <>
      <div className={classes.find}>
        <TextInput
          placeholder="Find a hero"
          aria-label="Find a hero"
          value={find}
          onChange={(event) => setFind(event.currentTarget.value)}
        />
      </div>
      {problem !== null && (
        <Alert color="red" m="xs" role="alert" withCloseButton onClose={() => setProblem(null)}>
          {problem}
        </Alert>
      )}
      {offers.length > 0 && (
        <Alert color="yellow" m="xs" title="Not legal in this format">
          <Text size="sm" mb="xs">
            {offers.map((offer) => `${offer.label}: ${offer.reason}`).join(". ")}. They still print
            until you archive them.
          </Text>
          <Button
            size="xs"
            loading={archive.isPending}
            onClick={() => archive.mutate(offers.map((offer) => offer.hero))}
          >
            Archive {plural(offered, "matchup", "matchups")}
          </Button>
        </Alert>
      )}
      <ul className={classes.rows}>
        {rows.map((row) => (
          <li key={`${row.plan.hero}|${row.plan.kind}|${row.plan.name}`}>
            <Link
              to="/decks/$deckId/matchups"
              params={{ deckId: String(deckId) }}
              search={planRef(row.plan)}
              className={classes.hero}
              data-open={open !== undefined && samePlan(open, planRef(row.plan))}
              aria-current={
                open !== undefined && samePlan(open, planRef(row.plan)) ? "true" : undefined
              }
            >
              <Face hero={row.without_hero ? row.label : row.plan.hero} />
              <span className={classes.heroText}>
                <span>{row.label}</span>
                <small data-warn={row.status === "needs_attention" || row.without_hero}>
                  {statusLine(row, tab.deck_target)}
                </small>
              </span>
              <span className={classes.size}>{row.deck_size}</span>
            </Link>
          </li>
        ))}
      </ul>
      {notStarted.length > 0 && (
        <>
          <div className={classes.sectionTitle}>
            <span>Not started ({tab.not_started.length})</span>
            <Button
              size="compact-xs"
              variant="subtle"
              loading={create.isPending}
              onClick={() => create.mutate(tab.not_started.map((hero) => hero.hero))}
            >
              Add all {tab.not_started.length}
            </Button>
          </div>
          <ul className={classes.rows}>
            {notStarted.map((hero) => (
              <li key={hero.hero}>
                <button
                  type="button"
                  className={classes.hero}
                  disabled={create.isPending}
                  onClick={() => create.mutate([hero.hero])}
                  title="Create its matchup"
                >
                  <Face hero={hero.hero} />
                  <span className={classes.heroText}>
                    <span>{hero.label}</span>
                    <small>Not started</small>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
