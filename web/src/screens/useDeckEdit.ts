import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import {
  deckEditOptions,
  deckEditQueryKey,
  deckQueryKey,
  decksQueryKey,
} from "../client/@tanstack/react-query.gen";
import {
  cancelEdit,
  leaveEmpty,
  moveCopy,
  resetRow,
  saveEdit,
  toggleItem,
} from "../client/sdk.gen";
import type { CardOut, EditOut, ItemChipOut, SavedOut } from "../client/types.gen";

type Call = (draft: string | null) => Promise<{ data: EditOut }>;

/**
 * A deck's edit of the card split and equipment. The server holds the draft and does
 * every rule: each action returns the whole edit, which is written into the cache as it
 * is, so the page keeps its place. Actions run one at a time, each with the draft id of
 * the one before.
 */
export function useDeckEdit(deckId: number) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<string | null>(null);
  const draftRef = useRef<string | null>(null);
  const [saved, setSaved] = useState<SavedOut | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const path = { deck_id: deckId };
  const keyOf = (id: string | null) =>
    deckEditQueryKey({ path, ...(id === null ? {} : { query: { draft: id } }) });
  // Each action's answer is the edit itself; it is only fetched again when asked for.
  const query = useQuery({
    ...deckEditOptions({ path, ...(draft === null ? {} : { query: { draft } }) }),
    staleTime: Number.POSITIVE_INFINITY,
    refetchOnMount: "always",
  });

  function use(id: string | null) {
    draftRef.current = id;
    setDraft(id);
  }
  // Leaving the screen drops the draft (best effort: the server expires it anyway).
  useEffect(
    () => () => {
      if (draftRef.current !== null) {
        void cancelEdit({ query: { draft: draftRef.current } });
      }
    },
    [],
  );
  /** A draft that expired or no longer fits the deck: back to the saved deck. */
  function failed(error: unknown) {
    setError(error);
    const code = errorCode(error);
    if (code === "draft_not_found" || code === "deck_changed") {
      use(null);
      queryClient.invalidateQueries({ queryKey: keyOf(null) });
      queryClient.invalidateQueries({ queryKey: deckQueryKey({ path }) });
    }
  }
  const act = useMutation({
    scope: { id: `edit-${deckId}` },
    mutationFn: (call: Call) => call(draftRef.current).then((answer) => answer.data),
    onMutate: () => setError(undefined),
    onSuccess: (edit) => {
      setSaved(null);
      queryClient.setQueryData(keyOf(edit.draft), edit);
      use(edit.draft);
    },
    onError: failed,
  });
  const save = useMutation({
    mutationFn: () =>
      saveEdit({
        path,
        body: { draft: draftRef.current },
        throwOnError: true,
      }).then((answer) => answer.data),
    onMutate: () => setError(undefined),
    onError: failed,
    onSuccess: (done) => {
      use(null);
      setSaved(done);
      queryClient.invalidateQueries({ queryKey: keyOf(null) });
      queryClient.invalidateQueries({ queryKey: deckQueryKey({ path }) });
      queryClient.invalidateQueries({ queryKey: decksQueryKey() });
    },
  });
  const cancel = useMutation({
    mutationFn: async () => {
      if (draftRef.current !== null) {
        await cancelEdit({ query: { draft: draftRef.current }, throwOnError: true });
      }
    },
    onMutate: () => setError(undefined),
    onError: failed,
    onSuccess: () => {
      use(null);
      setSaved(null);
      queryClient.invalidateQueries({ queryKey: keyOf(null) });
    },
  });

  const run = (call: Call) => act.mutate(call);
  const body = (card: CardOut) => ({ name: card.name, pitch: card.pitch });
  return {
    edit: query.data,
    saved,
    error,
    busy: act.isPending || save.isPending || cancel.isPending,
    move: (card: CardOut, toSideboard: boolean) =>
      run((id) =>
        moveCopy({
          path,
          body: { draft: id, ...body(card), to_sideboard: toSideboard },
          throwOnError: true,
        }),
      ),
    reset: (card: CardOut) =>
      run((id) => resetRow({ path, body: { draft: id, ...body(card) }, throwOnError: true })),
    toggle: (row: string, chip: ItemChipOut) =>
      run((id) =>
        toggleItem({
          path,
          body: { draft: id, row, ...body(chip.key), number: chip.number },
          throwOnError: true,
        }),
      ),
    leaveEmpty: (subject: string) =>
      run((id) => leaveEmpty({ path, body: { draft: id, subject }, throwOnError: true })),
    save: () => save.mutate(),
    cancel: () => cancel.mutate(),
    /** Save and say what happened; `null` when refused (`error` says why). */
    saveNow: () => save.mutateAsync().catch(() => null),
    /** Drop the draft; a failure (the draft expired) is reported like Cancel's. */
    discardNow: () => cancel.mutateAsync().catch(() => undefined),
  };
}

function errorCode(error: unknown): string | null {
  if (typeof error === "object" && error !== null && "error" in error) {
    return (error as { error: { code: string } }).error.code;
  }
  return null;
}
