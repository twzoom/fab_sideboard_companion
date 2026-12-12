import { Button, Group, Text } from "@mantine/core";
import { useMutation } from "@tanstack/react-query";
import { type DragEvent, type ReactNode, useEffect, useRef, useState } from "react";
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
  /** Called before the box changes (a question about the old entries no longer holds). */
  onChange?: () => void;
  /** Called with the message when the server can't check the entries. */
  onError?: (message: string) => void;
}

/** The entries of a drop box (a Fabrary pdf and/or card list): add, remove, paste. */
export function useDropBox({ active = true, onChange, onError }: Options = {}) {
  const [entries, setEntries] = useState<BoxEntryIn[]>([]);
  const [items, setItems] = useState<BoxItemOut[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const check = useMutation(checkImportMutation());

  async function add(added: BoxEntryIn[]) {
    if (added.length === 0) return;
    const next = [...entries, ...added];
    onChange?.();
    try {
      const box = await check.mutateAsync({ body: { entries: next } });
      setEntries(box.items.map((item) => next[item.entry] as BoxEntryIn));
      setItems(box.items.map((item, at) => ({ ...item, entry: at })));
      setProblems(box.problems);
    } catch (error) {
      onError?.(errorMessage(error));
    }
  }

  // Ctrl+V anywhere on the page adds the clipboard's text or files.
  const addRef = useRef(add);
  addRef.current = add;
  useEffect(() => {
    if (!active) return;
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
  }, [active]);

  async function addFiles(files: FileList | null) {
    if (files === null) return;
    await add(await Promise.all([...files].map(fileEntry)));
  }

  function remove(at: number) {
    onChange?.();
    const keep = (_: unknown, index: number) => index !== at;
    setEntries(entries.filter(keep));
    setItems(items.filter(keep).map((item, index) => ({ ...item, entry: index })));
  }

  return { entries, items, problems, checking: check.isPending, addFiles, remove };
}

type Box = ReturnType<typeof useDropBox>;

interface AreaProps {
  box: Box;
  title: ReactNode;
  hint: ReactNode;
}

/** The dashed area: drop files, or click to choose them. */
export function DropArea({ box, title, hint }: AreaProps) {
  const picker = useRef<HTMLInputElement>(null);
  function onDrop(event: DragEvent) {
    event.preventDefault();
    void box.addFiles(event.dataTransfer.files);
  }
  return (
    <div className={classes.drop}>
      <button
        type="button"
        className={classes.pick}
        onClick={() => picker.current?.click()}
        onDragOver={(event) => event.preventDefault()}
        onDrop={onDrop}
      >
        <b>{title}</b>
        <br />
        <Text span size="sm" c="dimmed">
          {hint}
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
          void box.addFiles(event.target.files);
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
          <Group gap="sm">
            <Text size="sm">
              {item.kind === "pdf" ? "PDF" : "Card list"}: {item.name ?? "pasted text"}
            </Text>
            <Button
              size="compact-xs"
              variant="subtle"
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
