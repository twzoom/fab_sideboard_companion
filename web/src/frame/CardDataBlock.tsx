import { Button, Group, Loader, Progress, Text } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import {
  cardDataOptions,
  cardDataQueryKey,
  dismissCardUpdateMutation,
} from "../client/@tanstack/react-query.gen";
import type { CappedListOut } from "../client/types.gen";
import type { CardUpdate } from "./useCardUpdate";

function Lines({ title, lines }: { title: string; lines: CappedListOut }) {
  if (lines.shown.length === 0) return null;
  return (
    <>
      <Text fw={600} size="sm" mt="xs">
        {title}
      </Text>
      <ul style={{ margin: "2px 0 0 18px", padding: 0 }}>
        {[...lines.shown, ...lines.rest].map((line) => (
          <li key={line}>
            <Text size="sm" span>
              {line}
            </Text>
          </li>
        ))}
      </ul>
    </>
  );
}

/** The card data version, its update with progress, and the summary of the last one. */
export function CardDataBlock({
  update,
  onNavigate,
}: {
  update: CardUpdate;
  onNavigate: () => void;
}) {
  const queryClient = useQueryClient();
  const { data } = useQuery(cardDataOptions());
  const dismiss = useMutation(dismissCardUpdateMutation());
  const [problem, setProblem] = useState<string | null>(null);
  const summary = data?.summary ?? null;

  async function drop() {
    try {
      await dismiss.mutateAsync({});
      setProblem(null);
    } catch (error) {
      setProblem(errorMessage(error));
    }
    await queryClient.invalidateQueries({ queryKey: cardDataQueryKey() });
  }

  return (
    <section>
      <Text c="dimmed" size="xs" tt="uppercase" mt="lg" mb={4}>
        Card data
      </Text>
      <Group justify="space-between">
        <Text size="sm">Version {data?.version ?? "unknown"}</Text>
        <Button size="xs" loading={update.running} onClick={() => void update.run()}>
          Update card data
        </Button>
      </Group>
      {update.running && (
        <div role="status">
          <Progress value={100} animated mt="sm" />
          <Text size="xs" c="dimmed" mt={4}>
            <Loader size="xs" type="dots" /> Downloading the card vault data and the legality pages.
            This takes a minute or two; your decks are updated right after.
          </Text>
        </div>
      )}
      {update.message !== null && (
        <Text size="sm" mt="sm" role="alert">
          {update.message}
        </Text>
      )}
      {update.lines !== null && (
        <div role="status">
          <Text size="sm" fw={600} mt="sm">
            {update.lines[0]}
          </Text>
          {update.lines.slice(1).map((line) => (
            <Text key={line} size="sm" c="dimmed">
              {line}
            </Text>
          ))}
        </div>
      )}
      {summary !== null && (
        <div
          style={{
            border: "1px solid var(--mantine-color-dark-4)",
            borderRadius: 8,
            padding: 12,
            marginTop: 12,
          }}
        >
          <Group justify="space-between">
            <Text fw={600}>{summary.heading}</Text>
            <Button size="compact-xs" variant="default" onClick={() => void drop()}>
              Dismiss
            </Button>
          </Group>
          <Text size="xs" c="dimmed">
            {summary.caption}
          </Text>
          <Lines title="New heroes" lines={summary.new_heroes} />
          <Lines title="Bans and legality changes" lines={summary.changes} />
          <Lines title="Matchups archived or restored" lines={summary.lifecycle} />
          {summary.flagged.length > 0 && (
            <Text fw={600} size="sm" mt="xs">
              Newly flagged decks
            </Text>
          )}
          {summary.flagged.map((deck) => (
            <div key={deck.deck_id}>
              <Link
                to="/decks/$deckId/deck"
                params={{ deckId: String(deck.deck_id) }}
                onClick={onNavigate}
              >
                Open {deck.name}
              </Link>
              <ul style={{ margin: "2px 0 0 18px", padding: 0 }}>
                {[...deck.lines.shown, ...deck.lines.rest].map((line) => (
                  <li key={line}>
                    <Text size="sm" span>
                      {line}
                    </Text>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {summary.unflagged !== null && (
            <Text size="xs" c="dimmed" mt="xs">
              {summary.unflagged}
            </Text>
          )}
          {summary.notes.map((note) => (
            <Text key={note} size="xs" c="dimmed" mt="xs">
              {note}
            </Text>
          ))}
        </div>
      )}
      {problem !== null && (
        <Text size="sm" c="red" mt="sm" role="alert">
          {problem}
        </Text>
      )}
    </section>
  );
}
