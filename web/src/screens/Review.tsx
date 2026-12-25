import { Alert, Button, Group, Radio, SegmentedControl, Text } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { errorMessage } from "../api";
import {
  applyReviewMutation,
  chooseReviewAllMutation,
  chooseReviewCoreMutation,
  chooseReviewFixMutation,
  chooseReviewMatchupMutation,
  deckReviewOptions,
  deckReviewQueryKey,
} from "../client/@tanstack/react-query.gen";
import type {
  BreakOut,
  CauseOut,
  Choice,
  CoreRowOut,
  FixOptionOut,
  ReviewOut,
} from "../client/types.gen";
import { DiscardReview } from "../frame/PendingBanner";

const CHOICE_TITLES: Record<Choice, string> = { follow: "Apply", preserve: "Ignore" };
const NO_FIX = "none";

function fixValue(fix: FixOptionOut) {
  return `${fix.kind}|${fix.card?.name ?? ""}|${fix.card?.pitch ?? ""}`;
}

/**
 * The pending change review of an update: the rules it breaks with their fixes and, per
 * cause, Apply or Ignore for each matchup. Every choice is saved at once, so the page
 * survives a reload; Finish review saves the update.
 */
export function Review() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  const id = Number(deckId);
  const path = { deck_id: id };
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [failure, setFailure] = useState<string | null>(null);
  const review = useQuery(deckReviewOptions({ path }));
  // Each answer is the whole review: the saves run in turn, so an older one never lands last, and
  // Finish waits for the choices before it.
  const scope = { id: `review-${id}` };
  const matchup = useMutation({ ...chooseReviewMatchupMutation(), scope });
  const all = useMutation({ ...chooseReviewAllMutation(), scope });
  const fix = useMutation({ ...chooseReviewFixMutation(), scope });
  const core = useMutation({ ...chooseReviewCoreMutation(), scope });
  const apply = useMutation({ ...applyReviewMutation(), scope });
  const none =
    review.error !== null &&
    typeof review.error === "object" &&
    "error" in review.error &&
    (review.error as { error: { code: string } }).error.code === "no_review";
  // The answer from after the last review is still there when the next one opens: only a new
  // answer counts.
  const gone = none && !review.isFetching;

  useEffect(() => {
    if (gone) void navigate({ to: "/decks/$deckId/matchups", params: { deckId }, replace: true });
  }, [gone, navigate, deckId]);

  function save(data: ReviewOut) {
    setFailure(null);
    queryClient.setQueryData(deckReviewQueryKey({ path }), data);
  }

  async function run<T>(call: Promise<T>, then: (done: T) => void) {
    try {
      then(await call);
    } catch (error) {
      setFailure(errorMessage(error));
    }
  }

  async function finish() {
    await run(apply.mutateAsync({ path }), async (done) => {
      await queryClient.invalidateQueries();
      await navigate({
        to: "/decks/$deckId/matchups",
        params: { deckId },
        state: { updated: done },
      });
    });
  }

  if (none) return null;
  const data = review.data;
  if (data === undefined) {
    if (review.error === null) return null;
    return (
      <Alert color="red" role="alert">
        {errorMessage(review.error)}
      </Alert>
    );
  }
  if (data.state === "needs_pick") {
    return (
      <>
        <Alert color="yellow" title="This update waits for a default loadout pick">
          The app can't ask for that pick. Discard the update: the deck stays as it was.
        </Alert>
        <Group mt="md">
          <DiscardReview deckId={id} />
        </Group>
      </>
    );
  }
  if (data.problem !== null) {
    return (
      <>
        <Alert color="red" title="This review can't be shown" role="alert">
          {data.problem}
        </Alert>
        <Group mt="md">
          <DiscardReview deckId={id} />
        </Group>
      </>
    );
  }
  return (
    <section aria-label="Review">
      <Text size="sm" c="dimmed">
        Nothing is saved to the deck until you finish the review. Matchups and the PDF keep the last
        approved state.
      </Text>
      {data.changes.length > 0 && (
        <ul>
          {data.changes.map((change) => (
            <li key={change}>{change}</li>
          ))}
        </ul>
      )}
      {failure !== null && (
        <Alert color="red" mt="sm" role="alert">
          {failure}
        </Alert>
      )}
      {data.breaks.length > 0 && (
        <>
          <Text fw={600} mt="md">
            Rules this update breaks · {data.breaks.length}
          </Text>
          {data.breaks.map((found) => (
            <BreakCard
              key={`${found.rule_id}|${found.card.name}|${found.card.pitch}`}
              found={found}
              onChoose={(kind) =>
                void run(
                  fix.mutateAsync({
                    path,
                    body: {
                      rule_id: found.rule_id,
                      card: found.card,
                      kind: kind?.kind ?? null,
                      replacement: kind?.card ?? null,
                    },
                  }),
                  save,
                )
              }
            />
          ))}
        </>
      )}
      {data.causes.length > 0 && (
        <>
          <Text fw={600} mt="md">
            Causes · {data.causes.length}
          </Text>
          <Text size="sm" c="dimmed">
            Apply lets the deck change flow through your rules. Ignore keeps the matchup as it was.
          </Text>
        </>
      )}
      {data.causes.map((cause) => (
        <CauseCard
          key={cause.ref}
          cause={cause}
          onAll={(choice) =>
            void run(all.mutateAsync({ path, body: { ref: cause.ref, choice } }), save)
          }
          onRow={(plan, choice) =>
            void run(matchup.mutateAsync({ path, body: { ref: cause.ref, plan, choice } }), save)
          }
        />
      ))}
      {data.core.length > 0 && (
        <>
          <Text fw={600} mt="md">
            Core tags · {data.core.length}
          </Text>
          <Text size="sm" c="dimmed">
            A filled core button means the card is core when you finish the review.
          </Text>
          {data.core.map((row) => (
            <CoreRow
              key={`${row.card.name}|${row.card.pitch}`}
              row={row}
              busy={core.isPending}
              onToggle={() =>
                void run(
                  core.mutateAsync({ path, body: { card: row.card, core: !row.core } }),
                  save,
                )
              }
            />
          ))}
        </>
      )}
      {data.matchups > 0 && (
        <Text size="sm" c="dimmed" mt="md">
          {data.matchups} matchups change when you finish: {data.preserving} keep their old deck (at
          least one cause ignored), the rest apply the changes.
        </Text>
      )}
      {data.blockers.map((blocker) => (
        <Alert key={blocker} color="red" mt="xs">
          {blocker}: switch it to Apply to finish.
        </Alert>
      ))}
      <Group mt="md">
        <Button onClick={() => void finish()} disabled={!data.can_apply} loading={apply.isPending}>
          Finish review
        </Button>
        <DiscardReview deckId={id} />
      </Group>
    </section>
  );
}

function BreakCard({
  found,
  onChoose,
}: {
  found: BreakOut;
  onChoose: (fix: FixOptionOut | null) => void;
}) {
  const value = found.chosen === null ? NO_FIX : fixValue(found.chosen);
  return (
    <Alert color="gray" mt="xs" title={found.text}>
      {found.heroes.length > 0 && (
        <Text size="sm" c="dimmed">
          Used in: {found.heroes.join(", ")}
        </Text>
      )}
      <Radio.Group
        value={value}
        onChange={(next) =>
          onChoose(found.fixes.find((option) => fixValue(option) === next) ?? null)
        }
        aria-label={`Fix: ${found.text}`}
      >
        {found.fixes.map((option) => (
          <Radio key={fixValue(option)} value={fixValue(option)} label={option.text} mt="xs" />
        ))}
        <Radio value={NO_FIX} label="No fix (the rule stays broken)" mt="xs" />
      </Radio.Group>
    </Alert>
  );
}

function CauseCard({
  cause,
  onAll,
  onRow,
}: {
  cause: CauseOut;
  onAll: (choice: Choice) => void;
  onRow: (plan: CauseOut["rows"][number]["plan"], choice: Choice) => void;
}) {
  return (
    <Alert
      color="gray"
      mt="sm"
      title={`${cause.title} · default ${CHOICE_TITLES[cause.default].toLowerCase()}`}
    >
      <Group gap="xs" mb="xs">
        <Button size="compact-xs" variant="default" onClick={() => onAll("follow")}>
          Apply all
        </Button>
        <Button
          size="compact-xs"
          variant="default"
          disabled={!cause.can_preserve_all}
          onClick={() => onAll("preserve")}
        >
          Ignore all
        </Button>
      </Group>
      {cause.rows.map((row) => (
        <div key={`${row.plan.hero}|${row.plan.kind}|${row.plan.name}`}>
          <Group justify="space-between" wrap="nowrap" mt="xs">
            <div>
              <Text fw={600}>{row.label}</Text>
              <Text size="sm" c="dimmed">
                Apply: {row.change}
              </Text>
              {row.follow_only && (
                <Text size="sm" c="yellow">
                  Ignore is not offered: the old result needs a card the deck can't give.
                </Text>
              )}
            </div>
            <SegmentedControl
              size="xs"
              aria-label={`Choice for ${row.label}`}
              value={row.chosen}
              data={row.offered.map((choice) => ({ value: choice, label: CHOICE_TITLES[choice] }))}
              onChange={(choice) => onRow(row.plan, choice as Choice)}
            />
          </Group>
          {row.error !== null && (
            <Alert color="red" mt="xs">
              Ignore can't keep this matchup's old deck ({row.error}). Switch it to Apply to finish
              the review.
            </Alert>
          )}
        </div>
      ))}
    </Alert>
  );
}

function CoreRow({
  row,
  busy,
  onToggle,
}: {
  row: CoreRowOut;
  busy: boolean;
  onToggle: () => void;
}) {
  const name = row.card.pitch === 0 ? row.card.name : `${row.card.name} (pitch ${row.card.pitch})`;
  return (
    <Group gap="sm" mt="xs" wrap="nowrap">
      <Button
        variant={row.core ? "filled" : "default"}
        size="compact-xs"
        aria-label={`${row.core ? "Unlock" : "Lock"} ${row.card.name} as core`}
        aria-pressed={row.core}
        title="Core: this card is never swapped out"
        disabled={busy}
        onClick={onToggle}
      >
        core
      </Button>
      <Text>{name}</Text>
      <Text size="sm" c="dimmed">
        {row.why}
      </Text>
    </Group>
  );
}
