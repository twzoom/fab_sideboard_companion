import { Alert, Button, Select, Text } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type Ref, useEffect, useRef, useState } from "react";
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
  picker: Ref<HTMLButtonElement>;
}

/** One place to add a Fabrary pdf and/or card list; Import makes the deck. */
export function ImportBox({ first, picker }: Props) {
  const [format, setFormat] = useState<Format | null>(null);
  const [options, setOptions] = useState<Format[]>([]);
  const [failure, setFailure] = useState<string | null>(null);
  const section = useRef<HTMLElement>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const importDeck = useMutation({
    ...importDeckMutation(),
    // Keep Import disabled until the new deck opens so a second click can't create a copy.
    onSuccess: async (done) => {
      await queryClient.invalidateQueries({ queryKey: decksQueryKey() });
      await navigate({
        to: "/decks/$deckId/matchups",
        params: { deckId: String(done.deck_id) },
        state: { imported: done },
      });
    },
  });
  const box = useDropBox({
    submitting: importDeck.isPending,
    onChange: clearQuestion,
    onError: setFailure,
  });

  // Paste works from the top of a long list. Bring the result and its next action into view.
  useEffect(() => {
    if (box.checking || box.items.length || box.problems.length || failure) {
      section.current?.scrollIntoView({ block: "nearest" });
    }
  }, [box.checking, box.items.length, box.problems.length, failure]);

  function clearQuestion() {
    setFailure(null);
    setOptions([]);
    setFormat(null);
  }

  async function submit() {
    setFailure(null);
    try {
      await importDeck.mutateAsync({ body: { entries: box.entries, format } });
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
  return (
    <section ref={section} className={first ? classes.first : classes.more}>
      {!first && (
        <Text size="sm" mb="sm">
          <b>Import creates a new deck</b>, even if you've imported it before.
        </Text>
      )}
      <DropArea box={box} ref={picker} />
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
        <Button mt="sm" onClick={() => void submit()} loading={box.busy}>
          Import
        </Button>
      )}
    </section>
  );
}
