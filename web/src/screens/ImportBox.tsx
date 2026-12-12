import { Alert, Button, Select, Text } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage, FORMAT_NAMES } from "../api";
import { decksQueryKey, importDeckMutation } from "../client/@tanstack/react-query.gen";
import type { Format, FormatNeededOut } from "../client/types.gen";
import { BoxItems, DropArea, useDropBox } from "./dropBox";
import classes from "./ImportBox.module.css";

function isFormatNeeded(error: unknown): error is FormatNeededOut {
  return (
    typeof error === "object" &&
    error !== null &&
    "error" in error &&
    (error as FormatNeededOut).error.code === "format_needed"
  );
}

interface Props {
  /** The first visit: the drop area is the whole page. */
  first: boolean;
}

/** One place to add a Fabrary pdf and/or card list; Import makes the deck. */
export function ImportBox({ first }: Props) {
  const [format, setFormat] = useState<Format | null>(null);
  const [options, setOptions] = useState<Format[]>([]);
  const [failure, setFailure] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const importDeck = useMutation(importDeckMutation());
  const box = useDropBox({ onChange: clearQuestion, onError: setFailure });

  function clearQuestion() {
    setFailure(null);
    setOptions([]);
    setFormat(null);
  }

  async function submit() {
    setFailure(null);
    try {
      const done = await importDeck.mutateAsync({ body: { entries: box.entries, format } });
      await queryClient.invalidateQueries({ queryKey: decksQueryKey() });
      await navigate({
        to: "/decks/$deckId/matchups",
        params: { deckId: String(done.deck_id) },
        state: { imported: done },
      });
    } catch (error) {
      if (isFormatNeeded(error)) {
        setOptions(error.error.options);
        setFormat(error.error.options[0] ?? null);
        setFailure(error.error.message);
      } else {
        setFailure(errorMessage(error));
      }
    }
  }

  const needsFormat = options.length > 0;
  const busy = importDeck.isPending || box.checking;
  return (
    <section className={first ? classes.first : classes.more}>
      <DropArea
        box={box}
        title={
          first ? "Drop your Fabrary registration PDF here" : "Drop a PDF here to add another deck"
        }
        hint="or click to choose it. You can also paste the card list."
      />
      {first && box.items.length === 0 && (
        <Text size="sm" c="dimmed" mt="sm">
          On Fabrary, open your deck and choose the registration PDF export. Your matchups and notes
          come along, ready to print.
        </Text>
      )}
      <BoxItems box={box} />
      {box.problems.map((problem) => (
        <Alert key={problem} color="yellow" mt="sm">
          {problem}
        </Alert>
      ))}
      {failure !== null && (
        <Alert color={needsFormat ? "blue" : "red"} mt="sm" role="alert">
          {failure}
        </Alert>
      )}
      {needsFormat && (
        <Select
          mt="sm"
          label="Format"
          data={options.map((value) => ({ value, label: FORMAT_NAMES[value] }))}
          value={format}
          onChange={(value) => setFormat(value as Format | null)}
          allowDeselect={false}
        />
      )}
      {box.items.length > 0 && (
        <Button mt="sm" onClick={() => void submit()} loading={busy}>
          Import
        </Button>
      )}
    </section>
  );
}
