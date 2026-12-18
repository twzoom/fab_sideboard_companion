import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Group,
  Menu,
  SegmentedControl,
  Select,
  Stack,
  Text,
  Textarea,
  Title,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { errorMessage } from "../api";
import { matchupsOptions } from "../client/@tanstack/react-query.gen";
import type {
  EditorLineOut,
  EquipSlotOut,
  FlagViewOut,
  MatchupOut,
  PlanOut,
  TurnOrder,
} from "../client/types.gen";
import { Face } from "../frame/Banner";
import { PITCH_COLORS } from "../frame/PitchBar";
import { useLeaveWarning } from "../frame/useLeaveWarning";
import { AcknowledgeAllDialog } from "./AcknowledgeAllDialog";
import classes from "./Matchups.module.css";
import { DeleteDialog, NewPlanDialog, RenameDialog } from "./PlanDialogs";
import { ShareDialog } from "./ShareDialog";
import { type Answer, SharedChoice } from "./SharedChoice";
import { SuggestionHint } from "./SuggestionHint";
import { rowKey } from "./useAttentionFilter";
import { cardId, planRef, samePlan, usePlanEdits } from "./usePlanEdits";
import { useShare } from "./useShare";

/** The main deck rows shown before "Show all": the changed ones, then a few more. */
const MAIN_ROWS = 8;

/** How long typing has to rest before a note is saved, in milliseconds. */
const NOTE_DELAY = 800;

const TURN_CHOICES = [
  { value: "default", label: "Default" },
  { value: "first", label: "Go first" },
  { value: "second", label: "Go second" },
  { value: "no_preference", label: "No preference" },
];

const KIND_NAMES = { plain: "Plain", first: "Going first", second: "Going second" } as const;

function planName(plan: PlanOut): string {
  return plan.kind === "custom" ? plan.name : KIND_NAMES[plan.kind];
}

function sign(count: number): string {
  return count > 0 ? `+${count}` : `−${-count}`;
}

/** One plan: header, notes, cards, then equipment and messages; every edit saved at once. */
export function MatchupEditor({
  deckId,
  page,
  error,
  onError,
  notices,
}: {
  deckId: number;
  page: MatchupOut;
  error: unknown;
  onError: (error: unknown) => void;
  /** More messages about the open plan, shown with the editor's own. */
  notices?: ReactNode;
}) {
  const edits = usePlanEdits(deckId, planRef(page.plan), onError);
  const navigate = useNavigate();
  const [dialog, setDialog] = useState<"new" | "rename" | "delete" | null>(null);
  const open = (plan: PlanOut) => {
    setDialog(null);
    void navigate({
      to: "/decks/$deckId/matchups",
      params: { deckId: String(deckId) },
      search: planRef(plan),
    });
  };
  /** After a delete: another plan of the hero, else the first of the list. */
  const afterDelete = () => {
    const other = page.plans.find((plan) => !samePlan(planRef(plan), planRef(page.plan)));
    setDialog(null);
    void navigate({
      to: "/decks/$deckId/matchups",
      params: { deckId: String(deckId) },
      search: other === undefined ? {} : planRef(other),
    });
  };
  const readOnly = page.archived_reason !== null;
  const size = page.result?.match_deck_count;
  return (
    <div className={classes.editor}>
      <Group gap="md" wrap="wrap">
        <Face hero={page.without_hero ? page.label : page.plan.hero} />
        <div>
          <Title order={2} size={22}>
            {page.label}
          </Title>
          {page.full_name !== null && (
            <Text size="xs" c="dimmed">
              {page.full_name}
            </Text>
          )}
        </div>
        {size !== undefined && (
          <Text size="lg" c={size === page.deck_target ? undefined : "yellow"}>
            {size} of {page.deck_target} cards
          </Text>
        )}
        <Plans deckId={deckId} page={page} onAdd={() => setDialog("new")} />
        <PlanMenu page={page} onPick={setDialog} />
        <TurnChoice page={page} disabled={readOnly} onChange={edits.setTurnOrder} />
      </Group>
      {dialog === "new" && (
        <NewPlanDialog
          deckId={deckId}
          hero={page.plan.hero}
          onClose={() => setDialog(null)}
          onCreated={(created) => open(created.plan)}
        />
      )}
      {dialog === "rename" && (
        <RenameDialog
          deckId={deckId}
          plan={planRef(page.plan)}
          onClose={() => setDialog(null)}
          onRenamed={(renamed) => open(renamed.plan)}
        />
      )}
      {dialog === "delete" && (
        <DeleteDialog
          deckId={deckId}
          plan={planRef(page.plan)}
          onClose={() => setDialog(null)}
          onDeleted={afterDelete}
        />
      )}
      {readOnly && (
        <Alert color="gray" mt="sm">
          Archived ({page.archived_reason}). It never prints and is left out of the list.
        </Alert>
      )}
      {page.without_hero && <PickHero deckId={deckId} page={page} edits={edits} />}
      {page.target !== null && (
        <Text size="sm" c="dimmed" mt="sm">
          Covers{" "}
          {page.target.heroes.length === 0
            ? "no hero yet"
            : page.target.heroes.map((hero) => hero.label).join(", ")}
        </Text>
      )}
      <Notes page={page} edits={edits} disabled={readOnly} />
      <div className={classes.editorColumns}>
        {page.editor !== null && page.result !== null && (
          <Cards deckId={deckId} page={page} edits={edits} disabled={readOnly} />
        )}
        {/* What comes and goes with an edit is shown here, so the cards never move. */}
        <aside className={classes.aside}>
          <Equipment page={page} edits={edits} disabled={readOnly} />
          {error !== undefined && (
            <Alert
              color="red"
              mt="sm"
              role="alert"
              withCloseButton
              onClose={() => onError(undefined)}
            >
              {errorMessage(error)}
            </Alert>
          )}
          {page.message !== null && (
            <Alert color="yellow" mt="sm">
              {page.message}
            </Alert>
          )}
          {notices}
          {page.flags !== null && (
            <Flags deckId={deckId} page={page} edits={edits} disabled={readOnly} />
          )}
          <SuggestionHint deckId={deckId} hero={page.plan.hero} />
        </aside>
      </div>
    </div>
  );
}

type Edits = ReturnType<typeof usePlanEdits>;

function Plans({ deckId, page, onAdd }: { deckId: number; page: MatchupOut; onAdd: () => void }) {
  // A lone plain plan is no choice: its badge would say nothing.
  const shown = page.plans.length > 1 || page.plans.some((plan) => plan.kind !== "plain");
  const badges = shown ? page.plans : [];
  return (
    <Group gap={6} aria-label="Plans of this hero">
      {badges.map((plan) => {
        const here = planRef(plan);
        const open = here.kind === page.plan.kind && here.name === page.plan.name;
        return (
          <Link
            key={`${plan.kind}|${plan.name}`}
            to="/decks/$deckId/matchups"
            params={{ deckId: String(deckId) }}
            search={here}
            aria-current={open ? "true" : undefined}
          >
            <Badge variant={open ? "filled" : "light"} style={{ cursor: "pointer" }}>
              {planName(plan)}
            </Badge>
          </Link>
        );
      })}
      <Button
        size="compact-xs"
        variant="default"
        radius="xl"
        onClick={onAdd}
        disabled={page.archived_reason !== null || page.without_hero}
        aria-label="Add plan"
      >
        + Plan
      </Button>
    </Group>
  );
}

/** Rename (custom plans only) and Delete of the open plan; an archived plan can be both. */
function PlanMenu({
  page,
  onPick,
}: {
  page: MatchupOut;
  onPick: (dialog: "rename" | "delete") => void;
}) {
  return (
    <Menu position="bottom-end">
      <Menu.Target>
        <ActionIcon variant="subtle" aria-label="Plan actions">
          ⋯
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        {page.plan.kind === "custom" && (
          <Menu.Item onClick={() => onPick("rename")}>Rename plan</Menu.Item>
        )}
        <Menu.Item color="red" onClick={() => onPick("delete")}>
          Delete plan…
        </Menu.Item>
      </Menu.Dropdown>
    </Menu>
  );
}

function TurnChoice({
  page,
  disabled,
  onChange,
}: {
  page: MatchupOut;
  disabled: boolean;
  onChange: Edits["setTurnOrder"];
}) {
  if (page.plan.kind === "first" || page.plan.kind === "second") {
    return (
      <Text size="sm" c="dimmed" maw={420} ml="auto">
        {page.preference}
      </Text>
    );
  }
  const note = page.turn_order !== null ? null : (page.result?.turn_order ?? null);
  return (
    <div className={classes.turn}>
      <SegmentedControl
        aria-label="Turn order"
        size="xs"
        disabled={disabled}
        data={TURN_CHOICES}
        value={page.turn_order ?? "default"}
        onChange={(value) => void onChange(value === "default" ? null : (value as TurnOrder))}
      />
      {note !== null && (
        <Text size="xs" c="dimmed">
          {note}
        </Text>
      )}
    </div>
  );
}

function PickHero({ deckId, page, edits }: { deckId: number; page: MatchupOut; edits: Edits }) {
  const navigate = useNavigate();
  const [hero, setHero] = useState<string | null>(null);
  return (
    <Alert color="yellow" mt="sm" title="Which hero is this?">
      <Text size="sm" mb="xs">
        Fabrary calls this "{page.fabrary_name ?? page.label}". It prints under that name until you
        pick a hero; its notes and swaps stay.
      </Text>
      <Group gap="xs" align="flex-end">
        <Select
          aria-label="Hero"
          placeholder="Search heroes"
          searchable
          data={page.heroes_to_pick.map((entry) => ({ value: entry.hero, label: entry.label }))}
          value={hero}
          onChange={setHero}
        />
        <Button
          disabled={hero === null}
          onClick={async () => {
            if (hero === null) return;
            const done = await edits.pickHero(hero);
            if (done !== undefined) {
              void navigate({
                to: "/decks/$deckId/matchups",
                params: { deckId: String(deckId) },
                search: planRef(done.plan),
              });
            }
          }}
        >
          Pick hero
        </Button>
      </Group>
    </Alert>
  );
}

function FlagRow({
  flag,
  action,
  label,
  more,
}: {
  flag: FlagViewOut;
  action?: () => void;
  label?: string;
  more?: ReactNode;
}) {
  const color = flag.level === "error" ? "red" : flag.level === "warning" ? "yellow" : "blue";
  return (
    <Group gap="xs" wrap="nowrap" align="flex-start" mb={6}>
      <Badge color={color} variant="light">
        {flag.level}
      </Badge>
      <Text size="sm" style={{ flex: 1 }}>
        {flag.message}
      </Text>
      {action !== undefined && (
        <Stack gap={4} align="flex-end">
          <Button size="compact-xs" variant="default" onClick={action}>
            {label}
          </Button>
          {more}
        </Stack>
      )}
    </Group>
  );
}

function Flags({
  deckId,
  page,
  edits,
  disabled,
}: {
  deckId: number;
  page: MatchupOut;
  edits: Edits;
  disabled: boolean;
}) {
  const [everywhere, setEverywhere] = useState<FlagViewOut | null>(null);
  const list = useQuery(matchupsOptions({ path: { deck_id: deckId } }));
  /** The live matchups with an open warning of this kind. */
  const sharing = (code: string) =>
    (list.data?.rows ?? []).filter((row) =>
      row.flags.some((flag) => flag.level === "warning" && flag.code === code),
    );
  const here = rowKey(page.plan);
  const flags = page.flags;
  if (flags === null) return null;
  const any = flags.open.length + flags.infos.length + flags.acknowledged.length > 0;
  if (!any) return null;
  return (
    <section aria-label="Flags" className={classes.flags}>
      {flags.open.map((flag) => (
        <FlagRow
          key={flag.fingerprint}
          flag={flag}
          action={
            flag.level === "warning" && !disabled ? () => void edits.acknowledge(flag) : undefined
          }
          label="Acknowledge"
          more={
            // A stacking warning is acknowledged for the whole deck already.
            flag.kind !== "stacking" &&
            sharing(flag.code).some((row) => rowKey(row.plan) !== here) && (
              <Button size="compact-xs" variant="subtle" onClick={() => setEverywhere(flag)}>
                Acknowledge in all matchups
              </Button>
            )
          }
        />
      ))}
      {flags.infos.map((flag) => (
        <FlagRow key={flag.fingerprint} flag={flag} />
      ))}
      {flags.acknowledged.map((flag) => (
        <FlagRow
          key={flag.fingerprint}
          flag={flag}
          action={disabled ? undefined : () => void edits.withdraw(flag)}
          label="Withdraw"
        />
      ))}
      {everywhere !== null && (
        <AcknowledgeAllDialog
          deckId={deckId}
          flag={everywhere}
          rows={sharing(everywhere.code)}
          onClose={() => setEverywhere(null)}
        />
      )}
    </section>
  );
}

type NoteState = { kind: "idle" | "unsaved" | "saved" } | { kind: "failed"; error: unknown };

/** The note, saved a moment after typing stops, on leaving the box and when the editor goes. */
function Notes({ page, edits, disabled }: { page: MatchupOut; edits: Edits; disabled: boolean }) {
  const [text, setText] = useState(page.note);
  const [state, setState] = useState<NoteState>({ kind: "idle" });
  /** The text in the box. */
  const latest = useRef(page.note);
  /** The text last sent; `null` once that failed, so that it is sent again. */
  const sent = useRef<string | null>(page.note);
  const running = useRef(0);
  const timer = useRef<number | undefined>(undefined);
  const mounted = useRef(true);

  // The server's note replaces the text only while the box holds nothing unsaved.
  useEffect(() => {
    if (latest.current !== sent.current || running.current > 0) return;
    latest.current = page.note;
    sent.current = page.note;
    setText(page.note);
  }, [page.note]);

  const save = () => {
    window.clearTimeout(timer.current);
    const value = latest.current;
    if (value === sent.current) {
      // Typed back to what was sent before the wait was over.
      if (running.current === 0) {
        setState((now) => (now.kind === "unsaved" ? { kind: "saved" } : now));
      }
      return;
    }
    sent.current = value;
    running.current += 1;
    setState({ kind: "unsaved" });
    edits.saveNote(value).then(
      () => {
        running.current -= 1;
        if (running.current === 0 && latest.current === value) setState({ kind: "saved" });
      },
      (error: unknown) => {
        running.current -= 1;
        if (sent.current === value) sent.current = null;
        if (!mounted.current) edits.report(error);
        else if (latest.current === value) setState({ kind: "failed", error });
      },
    );
  };
  const saveRef = useRef(save);
  saveRef.current = save;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      saveRef.current();
    };
  }, []);
  useLeaveWarning(state.kind === "unsaved" || state.kind === "failed");

  const status = {
    idle: "",
    unsaved: "Saving…",
    saved: "Saved",
    failed: state.kind === "failed" ? errorMessage(state.error) : "",
  }[state.kind];
  return (
    <div>
      <Title order={3} size="sm" className={classes.heading}>
        Notes
      </Title>
      <Textarea
        aria-label="Notes"
        autosize
        minRows={2}
        disabled={disabled}
        value={text}
        onChange={(event) => {
          latest.current = event.currentTarget.value;
          setText(latest.current);
          setState({ kind: "unsaved" });
          window.clearTimeout(timer.current);
          timer.current = window.setTimeout(() => saveRef.current(), NOTE_DELAY);
        }}
        onBlur={save}
      />
      {/* Always one line: the cards below must not move. */}
      <Text
        size="xs"
        c={state.kind === "failed" ? "red" : "dimmed"}
        truncate
        title={status}
        aria-live="polite"
      >
        {status || "\u00a0"}
      </Text>
    </div>
  );
}

function Cards({
  deckId,
  page,
  edits,
  disabled,
}: {
  deckId: number;
  page: MatchupOut;
  edits: Edits;
  disabled: boolean;
}) {
  const [all, setAll] = useState(false);
  const editor = page.editor;
  if (editor === null) return null;
  const short = Math.max(MAIN_ROWS, changed(editor.main));
  const shownRows = all ? editor.main : editor.main.slice(0, short);
  const hidden = editor.main.length - short;
  return (
    <div className={classes.cards}>
      {editor.sideboard.length > 0 && (
        <section aria-label="Bring in from the sideboard">
          <Title order={3} size="sm" className={classes.heading}>
            Bring in from the sideboard
          </Title>
          {editor.sideboard.map((line) => (
            <CardRow
              canShare={!disabled && page.target === null}
              key={cardId(line.key)}
              deckId={deckId}
              line={line}
              edits={edits}
              disabled={disabled}
            />
          ))}
        </section>
      )}
      <section aria-label="Main deck">
        <Title order={3} size="sm" className={classes.heading}>
          Main deck
        </Title>
        {shownRows.map((line) => (
          <CardRow
            canShare={!disabled && page.target === null}
            key={cardId(line.key)}
            deckId={deckId}
            line={line}
            edits={edits}
            disabled={disabled}
          />
        ))}
        {hidden > 0 && (
          <div className={classes.row}>
            <Text className={classes.name} c="dimmed">
              {all
                ? "All main deck cards shown"
                : `${hidden} more main deck ${hidden === 1 ? "card" : "cards"}`}
            </Text>
            <Button size="compact-xs" variant="subtle" onClick={() => setAll(!all)}>
              {all ? "Show fewer" : "Show all"}
            </Button>
          </div>
        )}
      </section>
    </div>
  );
}

function Equipment({
  page,
  edits,
  disabled,
}: {
  page: MatchupOut;
  edits: Edits;
  disabled: boolean;
}) {
  const equipment = page.editor?.equipment ?? [];
  if (equipment.length === 0 || page.result === null) return null;
  return (
    <section aria-label="Equipment">
      <Title order={3} size="sm" className={classes.heading}>
        Equipment
      </Title>
      {slotKeys(equipment).map(([key, slot]) => (
        <div key={key} className={classes.slot}>
          {/* The label keeps its width and sits on the first line of wrapped buttons. */}
          <Text size="sm" c="dimmed" w={76} flex="none" lh="26px">
            {slot.group}
          </Text>
          <Group gap={6} flex={1}>
            <Button size="compact-sm" variant="filled" aria-pressed="true">
              {slot.worn.name}
            </Button>
            {slot.options.map((option) => (
              <Button
                key={option.name}
                size="compact-sm"
                variant="default"
                aria-pressed="false"
                disabled={disabled}
                onClick={() => void edits.setEquipment(slot.worn, option)}
              >
                {option.name}
              </Button>
            ))}
          </Group>
        </div>
      ))}
    </section>
  );
}

function changed(lines: EditorLineOut[]): number {
  return lines.filter((line) => line.now !== line.start).length;
}

function CardRow({
  canShare,
  deckId,
  line,
  edits,
  disabled,
}: {
  canShare: boolean;
  deckId: number;
  line: EditorLineOut;
  edits: Edits;
  disabled: boolean;
}) {
  const share = useShare(deckId);
  const [asked, setAsked] = useState<number | null>(null);
  // What was answered stays until the plan is left: the editor is opened again per plan.
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [sharing, setSharing] = useState(false);
  const count = edits.counts[cardId(line.key)] ?? line.now;
  const delta = count - line.start;
  const color = PITCH_COLORS[line.key.pitch]?.color;
  const isShared = line.shared !== "";

  function apply(next: number, how: Answer | null) {
    if (how === "everywhere" && next !== line.start) {
      share
        .mutateAsync({ card: line.key, swap: line.shared, change: next - line.start })
        .catch(edits.report);
    } else {
      edits.setCopies(line.key, next);
    }
  }

  function change(next: number) {
    if (isShared && (answer === null || next === line.start)) setAsked(next);
    else apply(next, answer);
  }

  return (
    <div className={classes.row}>
      <span className={classes.name}>
        <i className={classes.dot} style={{ background: color }} aria-hidden />
        {line.key.name}
        {isShared && (
          <Text span size="xs" c="dimmed" ml={6} title="Other matchups use this swap too">
            shared
          </Text>
        )}
      </span>
      {delta !== 0 && canShare && (
        <Button size="compact-xs" variant="subtle" onClick={() => setSharing(true)}>
          Use in more matchups
        </Button>
      )}
      <ActionIcon
        variant="default"
        size="sm"
        aria-label={`Remove one ${line.key.name}`}
        disabled={disabled || count <= line.min_now}
        onClick={() => change(count - 1)}
      >
        −
      </ActionIcon>
      <span
        className={classes.count}
        data-change={delta === 0 ? undefined : delta > 0 ? "in" : "out"}
      >
        {count}
        {delta !== 0 && ` (${sign(delta)})`}
      </span>
      <ActionIcon
        variant="default"
        size="sm"
        aria-label={`Add one ${line.key.name}`}
        disabled={disabled || count >= line.main + line.side}
        onClick={() => change(count + 1)}
      >
        +
      </ActionIcon>
      {asked !== null && (
        <SharedChoice
          card={line.key}
          heroes={[]}
          change={asked - line.start}
          onAnswer={(how) => {
            setAnswer(how);
            setAsked(null);
            apply(asked, how);
          }}
          onClose={() => setAsked(null)}
        />
      )}
      {sharing && (
        <ShareDialog
          deckId={deckId}
          card={line.key}
          change={delta}
          onClose={() => setSharing(false)}
        />
      )}
    </div>
  );
}

/** The slots with a key each: two hands can wear the same weapon, so the name alone repeats. */
function slotKeys(slots: EquipSlotOut[]): [string, EquipSlotOut][] {
  const seen = new Map<string, number>();
  return slots.map((slot) => {
    const base = `${slot.group}|${slot.worn.name}`;
    const nth = seen.get(base) ?? 0;
    seen.set(base, nth + 1);
    return [`${base}|${nth}`, slot];
  });
}
