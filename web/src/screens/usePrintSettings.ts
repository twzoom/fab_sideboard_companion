import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../api";
import { resetPdfSettings, savePdfSettings } from "../client/sdk.gen";
import type { PdfSettingsModel } from "../client/types.gen";

/** A change is saved this long after the last one (the preview waits the same). */
export const SETTLE_MS = 500;

/**
 * The print settings being edited. A change shows at once, and is saved shortly after the last
 * one; saves go one after the other, so the last change always wins. `flush` saves what is
 * waiting and resolves when every save is done: a download calls it first.
 */
export function usePrintSettings(saved: PdfSettingsModel | undefined) {
  const [draft, setDraft] = useState<PdfSettingsModel | undefined>(undefined);
  const [problem, setProblem] = useState<string | null>(null);
  const current = draft ?? saved;
  const latest = useRef(current);
  latest.current = current;
  const waiting = useRef<PdfSettingsModel | null>(null);
  const chain = useRef<Promise<unknown>>(Promise.resolve());
  const timer = useRef<number | undefined>(undefined);

  const flush = useCallback(() => {
    window.clearTimeout(timer.current);
    const next = waiting.current;
    waiting.current = null;
    if (next !== null) {
      chain.current = chain.current.then(async () => {
        // The chain never rejects: a failed save must not stop the ones after it.
        try {
          const { error } = await savePdfSettings({ body: next });
          setProblem(error === undefined ? null : errorMessage(error));
        } catch {
          setProblem(errorMessage(undefined));
        }
      });
    }
    return chain.current;
  }, []);

  // Leaving the screen saves what is still waiting.
  useEffect(() => () => void flush(), [flush]);

  function change(patch: Partial<PdfSettingsModel>) {
    if (latest.current === undefined) return;
    const next = { ...latest.current, ...patch };
    latest.current = next;
    setDraft(next);
    waiting.current = next;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void flush(), SETTLE_MS);
  }

  async function reset() {
    window.clearTimeout(timer.current);
    waiting.current = null;
    await chain.current;
    const { data, error } = await resetPdfSettings();
    if (data === undefined) {
      setProblem(errorMessage(error));
      return;
    }
    setProblem(null);
    latest.current = data;
    setDraft(data);
  }

  return { settings: current, change, reset, flush, problem };
}
