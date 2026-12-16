import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../api";
import { resetPdfSettings, savePdfSettings } from "../client/sdk.gen";
import type { PdfSettingsModel } from "../client/types.gen";

/** A change is saved this long after the last one (the preview waits the same). */
export const SETTLE_MS = 500;

// Kept outside the hook: a save started on the Print tab may still run after the tab is left, and
// the download button beside the tabs has to wait for it.
let saving: Promise<unknown> = Promise.resolve();
const editors = new Set<() => unknown>();

/** Save what is waiting on screen; resolves when every save is done. A download calls it first. */
export function saveSettingsNow(): Promise<unknown> {
  for (const flush of editors) flush();
  return saving;
}

/**
 * The print settings being edited. A change shows at once, and is saved shortly after the last
 * one; saves go one after the other, so the last change always wins.
 */
export function usePrintSettings(saved: PdfSettingsModel | undefined) {
  const [draft, setDraft] = useState<PdfSettingsModel | undefined>(undefined);
  const [problem, setProblem] = useState<string | null>(null);
  const current = draft ?? saved;
  const latest = useRef(current);
  latest.current = current;
  const waiting = useRef<PdfSettingsModel | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const flush = useCallback(() => {
    window.clearTimeout(timer.current);
    const next = waiting.current;
    waiting.current = null;
    if (next !== null) {
      saving = saving.then(async () => {
        // The chain never rejects: a failed save must not stop the ones after it.
        try {
          const { error } = await savePdfSettings({ body: next });
          setProblem(error === undefined ? null : errorMessage(error));
        } catch {
          setProblem(errorMessage(undefined));
        }
      });
    }
  }, []);

  // Leaving the screen saves what is still waiting.
  useEffect(() => {
    editors.add(flush);
    return () => {
      flush();
      editors.delete(flush);
    };
  }, [flush]);

  function change(patch: Partial<PdfSettingsModel>) {
    if (latest.current === undefined) return;
    const next = { ...latest.current, ...patch };
    latest.current = next;
    setDraft(next);
    waiting.current = next;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(flush, SETTLE_MS);
  }

  async function reset() {
    window.clearTimeout(timer.current);
    waiting.current = null;
    const request = saving.then(() => resetPdfSettings());
    // A download clicked meanwhile waits for the reset too.
    saving = request.catch(() => undefined);
    const { data, error } = await request;
    if (data === undefined) {
      setProblem(errorMessage(error));
      return;
    }
    setProblem(null);
    latest.current = data;
    setDraft(data);
  }

  return { settings: current, change, reset, problem };
}
