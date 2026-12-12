import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { errorMessage } from "../api";
import {
  takeQuietUpdateMutation,
  updateCardDataMutation,
} from "../client/@tanstack/react-query.gen";

/** How long the message of a quiet update stays (the summary is already gone). */
export const FADE_MS = 10_000;

/**
 * The card data update. It lives in the top bar, not in the Settings panel, so closing the panel
 * neither stops it nor loses its answer. An update that flagged no deck leaves a short message
 * that fades; one that did leaves its summary in the card data block until it is dismissed.
 */
export function useCardUpdate(watching: boolean) {
  const queryClient = useQueryClient();
  const update = useMutation(updateCardDataMutation());
  const quiet = useMutation(takeQuietUpdateMutation());
  const [message, setMessage] = useState<string | null>(null);
  const [lines, setLines] = useState<string[] | null>(null);

  useEffect(() => {
    // The message fades only while the panel is open: closed, nobody would see it.
    if (lines === null || !watching) return;
    const timer = window.setTimeout(() => setLines(null), FADE_MS);
    return () => window.clearTimeout(timer);
  }, [lines, watching]);

  async function run() {
    setMessage(null);
    setLines(null);
    try {
      const outcome = await update.mutateAsync({});
      // Every deck was moved to the new card data: nothing on screen is current any more.
      await queryClient.invalidateQueries();
      if (outcome.status === "updated") {
        const taken = await quiet.mutateAsync({});
        setLines(taken.lines);
        await queryClient.invalidateQueries();
      } else {
        setMessage(outcome.message);
      }
    } catch (error) {
      setMessage(errorMessage(error));
    }
  }

  return { run, running: update.isPending, message, lines };
}

export type CardUpdate = ReturnType<typeof useCardUpdate>;
