import { Alert, Button, Text, TextInput, Tooltip } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import { matchupsQueryKey } from "../client/@tanstack/react-query.gen";
import { archiveHeroes, createLivingLegendMatchups, createMatchups } from "../client/sdk.gen";
import type { MatchupRowOut, MatchupsOut } from "../client/types.gen";
import { Face } from "../frame/Banner";
import { ArchivedRows, CoveredRows, Section, UnreleasedRows } from "./ListSections";
import classes from "./Matchups.module.css";
import { DeleteDialog, NewPlanDialog } from "./PlanDialogs";
import { TargetDialog } from "./TargetDialog";
import { needsAttention, rowKey, useAttentionFilter } from "./useAttentionFilter";
import { type PlanRef, planRef, samePlan } from "./usePlanEdits";

/** The first open flag in short form, "+N" when there are more. */
function problemLine(row: MatchupRowOut): string {
  const [first, ...more] = row.flags;
  if (first === undefined) return row.reasons[0] ?? "Needs attention";
  return more.length === 0 ? first.short : `${first.short} +${more.length}`;
}

/** What a row says under the name: what is wrong, how far from a full deck, or Ready. */
export function statusLine(row: MatchupRowOut, target: number): string {
  if (row.without_hero) return "Which hero is this?";
  if (row.status === "needs_attention") return problemLine(row);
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
  const [newPlan, setNewPlan] = useState<string | null>(null);
  const [newTarget, setNewTarget] = useState(false);
  const [deleting, setDeleting] = useState<PlanRef | null>(null);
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
  const attention = useAttentionFilter(tab.rows, open === undefined ? "" : rowKey(open));
  const rows = tab.rows.filter(
    (row) => attention.shows(row) && matches(row.label, row.plan.hero, ...row.traits),
  );
  /** The other sections have nothing that needs attention: the filter hides them. */
  const others = <T,>(entries: T[], texts: (entry: T) => string[]) =>
    attention.on ? [] : entries.filter((entry) => matches(...texts(entry)));
  const heroTexts = (hero: { label: string; hero: string; traits: string[] }) => [
    hero.label,
    hero.hero,
    ...hero.traits,
  ];
  const notStarted = others(tab.not_started, heroTexts);
  const unreleased = others(tab.unreleased, heroTexts);
  const covered = others(tab.covered, heroTexts);
  const archived = others(tab.archived, (row) => [row.label, row.plan.hero, ...row.traits]);
  const noMatches =
    (needle !== "" || attention.on) &&
    [rows, notStarted, unreleased, covered, archived].every((found) => found.length === 0);
  const show = (plan: PlanRef) => void navigate({ to: ".", search: plan });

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
  const legends = useMutation({
    mutationFn: () => createLivingLegendMatchups({ path, throwOnError: true }).then((a) => a.data),
    onMutate: () => setProblem(null),
    onError: (error) => setProblem(errorMessage(error)),
    onSuccess: (answer) => {
      stalePages();
      queryClient.setQueryData(matchupsQueryKey({ path }), answer);
    },
  });
  const missing = tab.living_legend_missing;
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
      {(attention.count > 0 || attention.on) && (
        <div className={classes.targetButton}>
          <Button
            variant={attention.on ? "filled" : "default"}
            size="xs"
            fullWidth
            aria-pressed={attention.on}
            onClick={attention.toggle}
          >
            Needs attention ({attention.count})
          </Button>
        </div>
      )}
      <div className={classes.targetButton}>
        <Button variant="default" size="xs" fullWidth onClick={() => setNewTarget(true)}>
          New class/tag matchup…
        </Button>
      </div>
      {missing !== null && missing > 0 && (
        <Alert color="blue" m="xs" title="Living Legend heroes without a matchup">
          <Text size="sm" mb="xs">
            {plural(missing, "hero has", "heroes have")} reached Living Legend without a matchup.
          </Text>
          <Button size="xs" loading={legends.isPending} onClick={() => legends.mutate()}>
            Create {plural(missing, "matchup", "matchups")}
          </Button>
        </Alert>
      )}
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
          <li key={rowKey(row.plan)}>
            {/* On the whole link, so that the keyboard shows it too. */}
            <Tooltip
              multiline
              maw={320}
              position="right"
              events={{ hover: true, focus: true, touch: false }}
              disabled={row.flags.length === 0}
              label={row.flags.map((flag) => (
                <div key={`${flag.code}|${flag.message}`}>{flag.message}</div>
              ))}
            >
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
                  <small data-warn={needsAttention(row)}>{statusLine(row, tab.deck_target)}</small>
                </span>
                <span className={classes.size}>{row.deck_size}</span>
              </Link>
            </Tooltip>
          </li>
        ))}
      </ul>
      {noMatches && (
        <Text size="sm" c="dimmed" px="md" py="xs">
          No matches
        </Text>
      )}
      {notStarted.length > 0 && (
        <Section
          title="Not started"
          count={notStarted.length}
          searching={needle !== ""}
          action={
            <Button
              size="compact-xs"
              variant="subtle"
              loading={create.isPending}
              onClick={() => create.mutate(tab.not_started.map((hero) => hero.hero))}
            >
              Add all {tab.not_started.length}
            </Button>
          }
        >
          <ul className={classes.rows}>
            {notStarted.map((hero) => (
              <li key={hero.hero} className={classes.line}>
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
                <Button
                  size="compact-xs"
                  variant="subtle"
                  aria-label={`Add plan for ${hero.label}`}
                  onClick={() => setNewPlan(hero.hero)}
                >
                  Add plan…
                </Button>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {unreleased.length > 0 && (
        <Section title="Unreleased" count={unreleased.length} searching={needle !== ""}>
          <UnreleasedRows
            heroes={unreleased}
            busy={create.isPending}
            onCreate={(hero) => create.mutate([hero])}
            onAddPlan={setNewPlan}
          />
        </Section>
      )}
      {covered.length > 0 && (
        <Section title="Covered" count={covered.length} searching={needle !== ""}>
          <CoveredRows
            heroes={covered}
            busy={create.isPending}
            onCreate={(hero) => create.mutate([hero])}
          />
        </Section>
      )}
      {archived.length > 0 && (
        <Section title="Archived" count={archived.length} searching={needle !== ""}>
          <ArchivedRows
            rows={archived}
            onOpen={(row) => show(planRef(row.plan))}
            onDelete={(row) => setDeleting(planRef(row.plan))}
          />
        </Section>
      )}
      {newPlan !== null && (
        <NewPlanDialog
          deckId={deckId}
          hero={newPlan}
          onClose={() => setNewPlan(null)}
          onCreated={(created) => {
            setNewPlan(null);
            show(planRef(created.plan));
          }}
        />
      )}
      {newTarget && (
        <TargetDialog
          deckId={deckId}
          onClose={() => setNewTarget(false)}
          onCreated={(created) => {
            setNewTarget(false);
            show(planRef(created.plan));
          }}
        />
      )}
      {deleting !== null && (
        <DeleteDialog
          deckId={deckId}
          plan={deleting}
          onClose={() => setDeleting(null)}
          onDeleted={(gone) => {
            setDeleting(null);
            if (open !== undefined && samePlan(open, gone)) void navigate({ to: ".", search: {} });
          }}
        />
      )}
    </>
  );
}
