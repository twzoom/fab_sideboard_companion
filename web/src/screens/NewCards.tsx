import { Alert, Button, Group, Text } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../api";
import {
  dismissNewCardForMatchupMutation,
  dismissNewCardMutation,
  matchupNewCardsOptions,
  matchupNewCardsQueryKey,
  newCardsOptions,
  newCardsQueryKey,
} from "../client/@tanstack/react-query.gen";
import type { CardOut, NewCardOut, PlanOut } from "../client/types.gen";

const PITCH_WORDS = ["", "red", "yellow", "blue", "purple"];

/** A card's name, with its pitch when it has one. */
export function cardText(card: CardOut) {
  const word = PITCH_WORDS[card.pitch];
  return word ? `${card.name} (${word})` : card.name;
}

/**
 * The sideboard cards the last update added that no matchup holds, with matchups to try them in.
 * An edit can bring one of them in: the box is fetched again when another plan opens (`plan`), not
 * at the edit, where it would move the cards under the pointer.
 */
export function NewCards({ deckId, plan }: { deckId: number; plan: string }) {
  const path = { deck_id: deckId };
  const queryClient = useQueryClient();
  const [failure, setFailure] = useState<string | null>(null);
  const found = useQuery(newCardsOptions({ path }));
  const dismiss = useMutation(dismissNewCardMutation());
  const { refetch } = found;
  const shown = useRef(plan);
  useEffect(() => {
    if (shown.current === plan) return;
    shown.current = plan;
    void refetch();
  }, [plan, refetch]);
  const cards = found.data?.cards ?? [];
  if (cards.length === 0 && failure === null) return null;

  async function drop(card: CardOut) {
    setFailure(null);
    try {
      await dismiss.mutateAsync({ path, body: { card } });
      await queryClient.invalidateQueries({ queryKey: newCardsQueryKey({ path }) });
    } catch (error) {
      setFailure(errorMessage(error));
    }
  }

  return (
    <Alert color="blue" mb="md" title={`New sideboard cards (${cards.length})`}>
      {failure !== null && (
        <Text size="sm" c="red" role="alert">
          {failure}
        </Text>
      )}
      {cards.map((card) => (
        <div key={`${card.key.name}|${card.key.pitch}`}>
          <Group justify="space-between" mt="xs">
            <Text fw={600}>{cardText(card.key)}</Text>
            <Button size="compact-xs" variant="default" onClick={() => void drop(card.key)}>
              Dismiss
            </Button>
          </Group>
          {card.matchups.map((matchup) => (
            <Group key={`${matchup.plan.hero}|${matchup.plan.kind}|${matchup.plan.name}`} gap="sm">
              <div>
                <Text size="sm">{matchup.label}</Text>
                {matchup.reasons.map((reason) => (
                  <Text key={reason} size="xs" c="dimmed">
                    {reason}
                  </Text>
                ))}
              </div>
              <Link
                to="/decks/$deckId/matchups"
                params={{ deckId: String(deckId) }}
                search={{
                  hero: matchup.plan.hero,
                  kind: matchup.plan.kind,
                  name: matchup.plan.name || undefined,
                }}
              >
                Open matchup
              </Link>
            </Group>
          ))}
        </div>
      ))}
    </Alert>
  );
}

/** The new cards suggested for this matchup, as info lines on its page. */
export function NewCardFlags({ deckId, plan }: { deckId: number; plan: PlanOut }) {
  const path = { deck_id: deckId };
  const query = { hero: plan.hero, kind: plan.kind, name: plan.name };
  const queryClient = useQueryClient();
  const found = useQuery(matchupNewCardsOptions({ path, query }));
  const dismiss = useMutation(dismissNewCardForMatchupMutation());
  const [failure, setFailure] = useState<string | null>(null);
  const cards: NewCardOut[] = found.data?.cards ?? [];
  if (cards.length === 0) return null;

  async function drop(card: CardOut) {
    setFailure(null);
    try {
      await dismiss.mutateAsync({ path, body: { card, plan } });
      await queryClient.invalidateQueries({ queryKey: matchupNewCardsQueryKey({ path, query }) });
      await queryClient.invalidateQueries({ queryKey: newCardsQueryKey({ path }) });
    } catch (error) {
      setFailure(errorMessage(error));
    }
  }

  return (
    <>
      {failure !== null && (
        <Alert color="red" mb="xs" role="alert">
          {failure}
        </Alert>
      )}
      {cards.flatMap((card) =>
        card.matchups.map((matchup) => (
          <Alert key={`${card.key.name}|${card.key.pitch}`} color="blue" mb="xs">
            <Group justify="space-between" wrap="nowrap">
              <Text size="sm">{matchup.flag}</Text>
              <Button size="compact-xs" variant="default" onClick={() => void drop(card.key)}>
                Dismiss
              </Button>
            </Group>
          </Alert>
        )),
      )}
    </>
  );
}
