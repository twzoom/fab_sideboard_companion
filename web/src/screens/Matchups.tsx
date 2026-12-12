import { Alert, Text } from "@mantine/core";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearch } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import { matchupOptions, matchupsOptions } from "../client/@tanstack/react-query.gen";
import { LinkButton } from "../frame/links";
import { ImportBanner } from "./ImportBanner";
import { MatchupEditor } from "./MatchupEditor";
import { MatchupList } from "./MatchupList";
import classes from "./Matchups.module.css";
import { NewCardFlags, NewCards } from "./NewCards";
import { SuggestionHint } from "./SuggestionHint";
import { UpdateBanner } from "./UpdateBanner";
import { type PlanRef, planRef } from "./usePlanEdits";
import { ViewToggle } from "./ViewToggle";

 * The matchups tab: the plans and the heroes without one on the left, the open plan in the
 * middle and the suggestions and the link to the PDF preview on the right. Each column scrolls on
 * its own. The open plan is in the address; without one the first of the list is open.
 * the address; without one the first of the list is open.
 */
export function Matchups() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  const search = useSearch({ from: "/decks/$deckId/matchups" });
  const id = Number(deckId);
  const [error, setError] = useState<unknown>(undefined);
  const path = { deck_id: id };
  // The list stays mounted while it is fetched again: its scroll position is the user's.
  const list = useQuery({ ...matchupsOptions({ path }), placeholderData: keepPreviousData });
  const first = list.data?.rows[0];
  const open: PlanRef | undefined =
    search.hero !== undefined
      ? { hero: search.hero, kind: search.kind ?? "plain", name: search.name ?? "" }
      : first && planRef(first.plan);
  const page = useQuery({
    ...matchupOptions({ path, query: open ?? { hero: "" } }),
    enabled: open !== undefined,
    placeholderData: keepPreviousData,
  });

  return (
    <div className={classes.screen}>
      <div className={classes.banner}>
        <ImportBanner deckId={id} />
        <UpdateBanner deckId={id} />
        <NewCards deckId={id} />
      </div>
      <div className={classes.toggle}>
        <ViewToggle deckId={id} value="one" />
      </div>
      {list.error !== null && list.data === undefined ? (
        <Alert color="red" m="md" role="alert">
          {errorMessage(list.error)}
        </Alert>
      ) : (
        <div className={classes.columns}>
          <aside className={classes.list} aria-label="Matchups">
            {list.data !== undefined && <MatchupList deckId={id} tab={list.data} open={open} />}
          </aside>
          <section className={classes.plan} aria-label="Plan">
            {list.data?.message != null && <Alert color="yellow">{list.data.message}</Alert>}
            {open === undefined ? (
              list.data !== undefined &&
              list.data.message == null && (
                <Text c="dimmed">No matchups yet. Add one from the list.</Text>
              )
            ) : page.data !== undefined ? (
              <>
                <NewCardFlags deckId={id} plan={page.data.plan} />
                <MatchupEditor
                  key={`${page.data.plan.hero}|${page.data.plan.kind}|${page.data.plan.name}`}
                  deckId={id}
                  page={page.data}
                  error={error}
                  onError={setError}
                />
              </>
            ) : page.error !== null ? (
              <NoPlan message={errorMessage(page.error)} deckId={deckId} />
            ) : null}
          </section>
          <aside className={classes.paper} aria-label="Print">
            {page.data !== undefined && <SuggestionHint deckId={id} hero={page.data.plan.hero} />}
            <Text size="sm" c="dimmed" mb="xs">
              The PDF shows how the plans print.
            </Text>
            <LinkButton to="/decks/$deckId/print" params={{ deckId }} variant="default" size="xs">
              Preview the PDF
            </LinkButton>
          </aside>
        </div>
      )}
    </div>
  );
}

function NoPlan({ message, deckId }: { message: string; deckId: string }) {
  return (
    <Alert color="yellow" title="No such matchup" role="alert">
      <Text size="sm" mb="xs">
        {message}
      </Text>
      <Link to="/decks/$deckId/matchups" params={{ deckId }} search={{}}>
        Back to the first matchup
      </Link>
    </Alert>
  );
}
