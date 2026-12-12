import {
  Alert,
  Button,
  Checkbox,
  Loader,
  NumberInput,
  SegmentedControl,
  Switch,
  Text,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../api";
import {
  pdfSettingsOptions,
  pdfStatsOptions,
  printViewOptions,
} from "../client/@tanstack/react-query.gen";
import { pdfPreview } from "../client/sdk.gen";
import type {
  PageSize,
  PdfPitch,
  PdfSettingsModel,
  PrintViewOut,
  SheetField,
} from "../client/types.gen";
import { downloadPdf } from "./downloadPdf";
import { InstallPdfSupport } from "./InstallPdfSupport";
import classes from "./Print.module.css";
import { PrintStats } from "./PrintStats";
import { SETTLE_MS, usePrintSettings } from "./usePrintSettings";

const PAGE_SIZES: { value: PageSize; label: string }[] = [
  { value: "letter", label: "Letter" },
  { value: "a4", label: "A4" },
];

const PITCHES: { value: PdfPitch; label: string }[] = [
  { value: "text", label: "Words" },
  { value: "dots", label: "Dots" },
  { value: "number", label: "Number" },
];

const FIELDS: { value: SheetField; label: string }[] = [
  { value: "turn_order", label: "Turn order" },
  { value: "deck_size", label: "Deck size" },
  { value: "cards", label: "Card lines" },
  { value: "equipment", label: "Equipment lines" },
  { value: "note", label: "Note" },
];

function plural(count: number, one: string, many: string) {
  return `${count} ${count === 1 ? one : many}`;
}

/** How many matchups print, and how many are left out. */
export function countText(view: PrintViewOut) {
  if (view.matchups === 0) return "No matchups to print yet. Create one on the Matchups tab.";
  let text = plural(view.matchups, "matchup prints", "matchups print");
  if (view.needs_attention > 0) text += ` (${view.needs_attention} Needs attention)`;
  if (view.archived > 0) text += `, ${view.archived} archived`;
  return `${text}.`;
}

/**
 * The Print tab: the settings on the left, the PDF as it will print on the right. The preview is
 * the real PDF, made from the settings on screen a moment after the last change; the one on
 * screen stays until the next is ready.
 */
export function Print() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  const { download } = useSearch({ from: "/decks/$deckId/print" });
  const navigate = useNavigate();
  const id = Number(deckId);
  const path = { deck_id: id };
  const view = useQuery(printViewOptions({ path }));
  const saved = useQuery(pdfSettingsOptions());
  // The statistics list prints too: the preview follows its tags.
  const stats = useQuery(pdfStatsOptions({ path }));
  const statsKey = stats.data?.rows.map((row) => row.tag).join("|") ?? "";
  const { settings, change, reset, flush, problem } = usePrintSettings(saved.data);
  const [downloading, setDownloading] = useState(false);
  const [downloadProblem, setDownloadProblem] = useState<string | null>(null);

  const blocked =
    view.data === undefined ||
    view.data.unavailable !== null ||
    view.data.message !== null ||
    view.data.matchups === 0;
  const preview = usePreview(id, blocked ? undefined : settings, statsKey);

  async function save() {
    setDownloading(true);
    setDownloadProblem(null);
    await flush();
    setDownloadProblem(await downloadPdf(id, view.data?.deck_name ?? "deck"));
    setDownloading(false);
  }

  // "Export PDF" elsewhere leads here with `download`: save the file once the preview shows
  // the PDF can be made, then take the request out of the address so a reload doesn't repeat it.
  const asked = useRef(false);
  useEffect(() => {
    if (!download || asked.current || view.data === undefined) return;
    const ready = preview.url !== null;
    if (!blocked && !ready && preview.error === null) return;
    asked.current = true;
    void navigate({ to: ".", search: {}, replace: true });
    if (!blocked && ready) void save();
  });

  const unavailable = view.data?.unavailable;
  return (
    <div className={classes.screen}>
      <aside className={classes.settings} aria-label="Print settings">
        <Button fullWidth onClick={() => void save()} loading={downloading} disabled={blocked}>
          Download PDF
        </Button>
        {view.data !== undefined && (
          <Text size="sm" mt="xs">
            {countText(view.data)}
          </Text>
        )}
        {downloadProblem !== null && (
          <Text size="sm" c="red" role="alert" mt="xs">
            {downloadProblem}
          </Text>
        )}
        {settings !== undefined && (
          <SettingsForm settings={settings} change={change} reset={() => void reset()} />
        )}
        {problem !== null && (
          <Text size="sm" c="red" role="alert" mt="xs">
            {problem}
          </Text>
        )}
        <PrintStats deckId={id} />
      </aside>
      <section className={classes.preview} aria-label="Preview">
        {view.error !== null && view.data === undefined && (
          <Alert color="red" role="alert">
            {errorMessage(view.error)}
          </Alert>
        )}
        {unavailable != null && (
          <Alert color="red" title="The PDF can't be made" role="alert">
            {unavailable}
            {view.data?.can_install === true && <InstallPdfSupport />}
          </Alert>
        )}
        {view.data?.message != null && <Alert color="yellow">{view.data.message}</Alert>}
        {view.data?.matchups === 0 && unavailable == null && view.data.message == null && (
          <Text c="dimmed">Nothing to preview yet.</Text>
        )}
        {preview.error !== null && (
          <Alert color="red" role="alert">
            {preview.error}
          </Alert>
        )}
        {preview.url !== null && (
          <div className={classes.frame}>
            <iframe title="PDF preview" src={preview.url} className={classes.pdf} />
            {preview.busy && (
              <div className={classes.busy} role="status">
                <Loader size="xs" /> Updating the preview…
              </div>
            )}
          </div>
        )}
        {preview.url === null && preview.busy && (
          <div className={classes.busy} role="status">
            <Loader size="xs" /> Making the preview…
          </div>
        )}
      </section>
    </div>
  );
}

/**
 * The PDF for `settings` and the statistics list (`statsKey`), fetched a moment after they stop
 * changing (at once the first time).
 * An older request still running is cancelled; the object URL of a PDF replaced is released.
 */
function usePreview(deckId: number, settings: PdfSettingsModel | undefined, statsKey: string) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const shown = useRef<string | null>(null);
  // One key for everything the PDF is made from, so a change of either asks again.
  const wanted = settings === undefined ? undefined : JSON.stringify([settings, statsKey]);

  useEffect(() => {
    if (wanted === undefined) return;
    const controller = new AbortController();
    setBusy(true);
    const wait = shown.current === null ? 0 : SETTLE_MS;
    const timer = window.setTimeout(async () => {
      try {
        const { data, error: failed } = await pdfPreview({
          path: { deck_id: deckId },
          body: (JSON.parse(wanted) as [PdfSettingsModel, string])[0],
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        if (data === undefined) {
          setError(errorMessage(failed));
        } else {
          const next = URL.createObjectURL(data as Blob);
          if (shown.current !== null) URL.revokeObjectURL(shown.current);
          shown.current = next;
          setUrl(next);
          setError(null);
        }
      } catch {
        if (controller.signal.aborted) return;
        setError(errorMessage(undefined));
      }
      setBusy(false);
    }, wait);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [deckId, wanted]);

  useEffect(
    () => () => {
      if (shown.current !== null) URL.revokeObjectURL(shown.current);
    },
    [],
  );
  return { url, error, busy };
}

function SettingsForm({
  settings,
  change,
  reset,
}: {
  settings: PdfSettingsModel;
  change: (patch: Partial<PdfSettingsModel>) => void;
  reset: () => void;
}) {
  return (
    <form onSubmit={(event) => event.preventDefault()}>
      <h3 className={classes.heading}>Page</h3>
      <SegmentedControl
        fullWidth
        aria-label="Paper"
        data={PAGE_SIZES}
        value={settings.page_size}
        onChange={(value) => change({ page_size: value as PageSize })}
      />
      <NumField
        label="Font size (pt)"
        value={settings.font_pt}
        min={4}
        max={24}
        step={0.5}
        decimals
        onValid={(font_pt) => change({ font_pt })}
      />
      <NumField
        label="Columns"
        value={settings.columns}
        min={1}
        max={4}
        onValid={(columns) => change({ columns })}
      />
      <NumField
        label="Margins (mm)"
        value={settings.margin_mm}
        min={0}
        max={30}
        decimals
        onValid={(margin_mm) => change({ margin_mm })}
      />
      <Switch
        mt="xs"
        label="Footer: deck name, hero, date and page numbers"
        checked={settings.footer}
        onChange={(event) => change({ footer: event.currentTarget.checked })}
      />
      <h3 className={classes.heading}>Show</h3>
      <Checkbox.Group
        value={settings.fields}
        onChange={(fields) => change({ fields: fields as SheetField[] })}
      >
        <div className={classes.checks}>
          {FIELDS.map((field) => (
            <Checkbox key={field.value} value={field.value} label={field.label} />
          ))}
        </div>
      </Checkbox.Group>
      <Text size="sm" mt="xs">
        Pitch
      </Text>
      <SegmentedControl
        fullWidth
        aria-label="Pitch"
        data={PITCHES}
        value={settings.pitch}
        onChange={(value) => change({ pitch: value as PdfPitch })}
      />
      <Switch
        mt="xs"
        label="Print NEEDS ATTENTION"
        checked={settings.needs_attention}
        onChange={(event) => change({ needs_attention: event.currentTarget.checked })}
      />
      <Button variant="subtle" size="xs" mt="sm" onClick={reset}>
        Reset to defaults
      </Button>
    </form>
  );
}

/**
 * A number setting. What is typed stays on screen; only a number inside the range is passed on,
 * so typing "1" on the way to "12" never sends a font size the API would refuse.
 */
function NumField({
  label,
  value,
  min,
  max,
  step = 1,
  decimals = false,
  onValid,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  decimals?: boolean;
  onValid: (value: number) => void;
}) {
  const [text, setText] = useState<string | number>(value);
  // A value that changed elsewhere (a reset) replaces what was typed.
  useEffect(() => setText(value), [value]);
  return (
    <NumberInput
      label={label}
      mt="xs"
      min={min}
      max={max}
      step={step}
      allowDecimal={decimals}
      decimalScale={1}
      allowNegative={false}
      value={text}
      onChange={(next) => {
        setText(next);
        if (typeof next === "number" && next >= min && next <= max) onValid(next);
      }}
      onBlur={() => setText(value)}
    />
  );
}
