import { Alert, Button, Group, Select, Text } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type DragEvent, useEffect, useRef, useState } from "react";
import { errorMessage, FORMAT_NAMES } from "../api";
import {
  checkImportMutation,
  decksQueryKey,
  importDeckMutation,
} from "../client/@tanstack/react-query.gen";
import type { BoxEntryIn, BoxItemOut, Format, FormatNeededOut } from "../client/types.gen";
import classes from "./ImportBox.module.css";

/** The server reads at most 2 MB of a file: a bigger one is sent by size only, to be refused. */
const MAX_BYTES = 2 * 1024 * 1024;

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function fileEntry(file: File): Promise<BoxEntryIn> {
  if (file.size > MAX_BYTES) return { name: file.name, size: file.size };
  return { name: file.name, size: file.size, data: await readBase64(file) };
}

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
  const [entries, setEntries] = useState<BoxEntryIn[]>([]);
  const [items, setItems] = useState<BoxItemOut[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [format, setFormat] = useState<Format | null>(null);
  const [options, setOptions] = useState<Format[]>([]);
  const [failure, setFailure] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const check = useMutation(checkImportMutation());
  const importDeck = useMutation(importDeckMutation());

  async function add(added: BoxEntryIn[]) {
    if (added.length === 0) return;
    const next = [...entries, ...added];
    clearQuestion();
    try {
      const box = await check.mutateAsync({ body: { entries: next } });
      setEntries(box.items.map((item) => next[item.entry] as BoxEntryIn));
      setItems(box.items.map((item, at) => ({ ...item, entry: at })));
      setProblems(box.problems);
    } catch (error) {
      setFailure(errorMessage(error));
    }
  }

  // Ctrl+V anywhere on the page adds the clipboard's text or files.
  const addRef = useRef(add);
  addRef.current = add;
  useEffect(() => {
    async function onPaste(event: ClipboardEvent) {
      const data = event.clipboardData;
      if (data === null) return;
      const found: BoxEntryIn[] = await Promise.all([...data.files].map(fileEntry));
      const text = data.getData("text/plain");
      if (found.length === 0 && text.trim() !== "") {
        found.push({ text, size: new TextEncoder().encode(text).length });
      }
      if (found.length > 0) await addRef.current(found);
    }
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, []);

  async function addFiles(files: FileList | null) {
    if (files === null) return;
    await add(await Promise.all([...files].map(fileEntry)));
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    void addFiles(event.dataTransfer.files);
  }

  function clearQuestion() {
    setFailure(null);
    setOptions([]);
    setFormat(null);
  }

  function remove(at: number) {
    clearQuestion();
    const keep = (_: unknown, index: number) => index !== at;
    setEntries(entries.filter(keep));
    setItems(items.filter(keep).map((item, index) => ({ ...item, entry: index })));
  }

  async function submit() {
    setFailure(null);
    try {
      const done = await importDeck.mutateAsync({ body: { entries, format } });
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
  const busy = importDeck.isPending || check.isPending;
  return (
    <section className={first ? classes.first : classes.more}>
      <div className={classes.drop}>
        <button
          type="button"
          className={classes.pick}
          onClick={() => picker.current?.click()}
          onDragOver={(event) => event.preventDefault()}
          onDrop={onDrop}
        >
          <b>
            {first
              ? "Drop your Fabrary registration PDF here"
              : "Drop a PDF here to add another deck"}
          </b>
          <br />
          <Text span size="sm" c="dimmed">
            or click to choose it. You can also paste the card list.
          </Text>
        </button>
        <input
          ref={picker}
          type="file"
          multiple
          accept=".pdf,.txt"
          className={classes.file}
          aria-label="Choose Fabrary files"
          data-testid="file-input"
          onChange={(event) => {
            void addFiles(event.target.files);
            event.target.value = "";
          }}
        />
      </div>
      {first && items.length === 0 && (
        <Text size="sm" c="dimmed" mt="sm">
          On Fabrary, open your deck and choose the registration PDF export. Your matchups and notes
          come along, ready to print.
        </Text>
      )}
      {items.length > 0 && (
        <ul className={classes.items} aria-label="Ready to import">
          {items.map((item) => (
            <li key={`${item.kind}-${item.entry}`}>
              <Group gap="sm">
                <Text size="sm">
                  {item.kind === "pdf" ? "PDF" : "Card list"}: {item.name ?? "pasted text"}
                </Text>
                <Button
                  size="compact-xs"
                  variant="subtle"
                  onClick={() => remove(item.entry)}
                  aria-label={`Remove ${item.name ?? "pasted text"}`}
                >
                  Remove
                </Button>
              </Group>
            </li>
          ))}
        </ul>
      )}
      {problems.map((problem) => (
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
      {items.length > 0 && (
        <Button mt="sm" onClick={() => void submit()} loading={busy}>
          Import
        </Button>
      )}
    </section>
  );
}
