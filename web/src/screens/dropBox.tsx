import { Button, Group, Text } from "@mantine/core";
import { useMutation } from "@tanstack/react-query";
import { type Ref, useEffect, useEffectEvent, useRef, useState } from "react";
import { errorMessage } from "../api";
import { checkImportMutation } from "../client/@tanstack/react-query.gen";
import type { BoxEntryIn, BoxItemOut } from "../client/types.gen";
import classes from "./ImportBox.module.css";

/** The server reads at most 2 MB of a file: a bigger one is sent by size only, to be refused. */
const MAX_BYTES = 2 * 1024 * 1024;

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.onabort = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function fileEntry(file: File): Promise<BoxEntryIn> {
  if (file.size > MAX_BYTES) return { name: file.name, size: file.size };
  return { name: file.name, size: file.size, data: await readBase64(file) };
}

interface Options {
  /** Paste adds to the box only while it is shown. */
  active?: boolean;
  submitting: boolean;
  /** Called before the box changes (a question about the old entries no longer holds). */
  onChange?: () => void;
  /** Called with the message when the server can't check the entries. */
  onError?: (message: string) => void;
}

/** The entries of a drop box (a Fabrary pdf and/or card list): add, remove, paste. */
export function useDropBox({ active = true, submitting, onChange, onError }: Options) {
  const [entries, setEntries] = useState<BoxEntryIn[]>([]);
  const [items, setItems] = useState<BoxItemOut[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const check = useMutation(checkImportMutation());
  const input = useRef<HTMLInputElement>(null);
  const [checking, setChecking] = useState(false);
  const busy = checking || submitting;

  async function add(files: FileList | null, text = "") {
    if (busy || files === null || (!files.length && !text.trim())) return;
    setChecking(true);
    onChange?.();
    setProblems([]);
    let added: BoxEntryIn[];
    try {
      added = files.length
        ? await Promise.all([...files].map(fileEntry))
        : [{ text, size: new TextEncoder().encode(text).length }];
    } catch {
      onError?.("Couldn't read the selected files. Try choosing them again.");
      setChecking(false);
      return;
    }
    const next = [...entries, ...added];
    try {
      const box = await check.mutateAsync({ body: { entries: next } });
      setEntries(box.items.map((item) => next[item.entry] as BoxEntryIn));
      setItems(box.items.map((item, at) => ({ ...item, entry: at })));
      setProblems(box.problems);
    } catch (error) {
      onError?.(errorMessage(error));
    } finally {
      setChecking(false);
    }
  }

  const onPaste = useEffectEvent((event: ClipboardEvent) => {
    const data = event.clipboardData;
    if (!data || event.defaultPrevented || !input.current) return;
    const target = event.target instanceof Element ? event.target : document.activeElement;
    if (target?.closest('input, textarea, [contenteditable], [role="textbox"]')) return;
    // Removing a focused control can return focus to the body while a modal is still open.
    const dialog = '[role="dialog"], [role="alertdialog"], dialog[open]';
    const owner = target?.closest(dialog) ?? document.querySelector('[aria-modal="true"]');
    if (owner !== input.current.closest(dialog)) return;
    // Clipboard contents are only guaranteed to be readable during the event.
    void add(data.files, data.files.length ? "" : data.getData("text/plain"));
  });
  useEffect(() => {
    if (!active) return;
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  }, [active]);

  function remove(at: number) {
    onChange?.();
    setProblems([]);
    const keep = (_: unknown, index: number) => index !== at;
    setEntries(entries.filter(keep));
    setItems(items.filter(keep).map((item, index) => ({ ...item, entry: index })));
  }

  return { entries, items, problems, checking, busy, input, add, remove };
}

type Box = ReturnType<typeof useDropBox>;

interface AreaProps {
  box: Box;
  ref?: Ref<HTMLButtonElement>;
}

/** The dashed area: drop files, or click to choose them. */
export function DropArea({ box, ref }: AreaProps) {
  const [dragging, setDragging] = useState(false);
  return (
    <div>
      <button
        ref={ref}
        type="button"
        className={classes.pick}
        aria-disabled={box.busy}
        data-dragging={(dragging && !box.busy) || undefined}
        onClick={() => !box.busy && box.input.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(event.dataTransfer.types.includes("Files"));
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          void box.add(event.dataTransfer.files);
        }}
      >
        <b>Drop a registration PDF, a card list (.txt), or both</b>
        <Text span size="sm">
          <span className={classes.choose}>Choose files</span> or paste a card list
        </Text>
        <Text span size="sm" c="dimmed">
          Up to 2 MB each
        </Text>
      </button>
      <Text size="sm" mt="sm" ta="center">
        The registration PDF includes matchups and notes.
        <br />
        The card list adds the deck name, format and Fabrary link.
      </Text>
      {box.checking && (
        <Text size="sm" mt="sm" role="status">
          Checking files…
        </Text>
      )}
      <input
        ref={box.input}
        type="file"
        multiple
        accept=".pdf,.txt"
        hidden
        aria-label="Choose Fabrary files"
        data-testid="file-input"
        onChange={(event) => {
          void box.add(event.target.files);
          event.target.value = "";
        }}
      />
    </div>
  );
}

/** What the box holds, each with Remove. */
export function BoxItems({ box }: { box: Box }) {
  if (box.items.length === 0) return null;
  return (
    <ul className={classes.items} aria-label="Ready to import">
      {box.items.map((item) => (
        <li key={`${item.kind}-${item.entry}`}>
          <Group gap="sm" wrap="nowrap">
            <Text size="sm" className={classes.filename}>
              {item.kind === "pdf" ? "PDF" : "Card list"}: {item.name ?? "pasted text"}
            </Text>
            <Button
              size="compact-xs"
              variant="subtle"
              disabled={box.busy}
              onClick={() => box.remove(item.entry)}
              aria-label={`Remove ${item.name ?? "pasted text"}`}
            >
              Remove
            </Button>
          </Group>
        </li>
      ))}
    </ul>
  );
}
