import { Alert, Button, Group, Modal, Text } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import { discardReviewMutation } from "../client/@tanstack/react-query.gen";
import { LinkButton } from "./links";

/** Discard the deck's pending review, after a confirmation; then the deck opens on Matchups. */
export function DiscardReview({ deckId }: { deckId: number }) {
  const [asking, setAsking] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const discard = useMutation(discardReviewMutation());

  async function drop() {
    try {
      await discard.mutateAsync({ path: { deck_id: deckId } });
      await queryClient.invalidateQueries();
      setAsking(false);
      await navigate({ to: "/decks/$deckId/matchups", params: { deckId: String(deckId) } });
    } catch (error) {
      setFailure(errorMessage(error));
    }
  }

  return (
    <>
      <Button size="xs" variant="default" onClick={() => setAsking(true)}>
        Discard
      </Button>
      <Modal opened={asking} onClose={() => setAsking(false)} title="Discard this review?">
        <Text size="sm">
          The pending update is dropped: the deck, matchups and rules stay as they are. Update from
          Fabrary again to redo it.
        </Text>
        {failure !== null && (
          <Alert color="red" mt="sm" role="alert">
            {failure}
          </Alert>
        )}
        <Group justify="flex-end" mt="md">
          <Button variant="default" onClick={() => setAsking(false)}>
            Keep reviewing
          </Button>
          <Button onClick={() => void drop()} loading={discard.isPending}>
            Yes, discard
          </Button>
        </Group>
      </Modal>
    </>
  );
}

/** The pending update of a deck: matchups and the PDF keep the last approved state. */
export function PendingBanner({ deckId }: { deckId: number }) {
  return (
    <Alert color="yellow" radius={0} title="Review pending">
      <Group gap="sm">
        <Text size="sm">
          Matchups and the PDF keep the last approved state until you finish the review.
        </Text>
        <LinkButton to="/decks/$deckId/review" params={{ deckId: String(deckId) }} size="xs">
          Open review
        </LinkButton>
        <DiscardReview deckId={deckId} />
      </Group>
    </Alert>
  );
}
