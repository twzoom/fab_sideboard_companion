import { Alert, Button, Group, Modal, Radio, Text } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import {
  cancelUpdateMutation,
  confirmUpdateMutation,
  setUpdateSplitMutation,
  stageUpdateMutation,
} from "../client/@tanstack/react-query.gen";
import type { PdfSplitMode, UpdateOut } from "../client/types.gen";
import { BoxItems, DropArea, useDropBox } from "./dropBox";

interface Props {
  deckId: number;
  opened: boolean;
  onClose: () => void;
}

/** A refusal that a new check can fix: the deck changed since the stage. */
function isStale(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "error" in error &&
    (error as { error: { code: string } }).error.code === "deck_changed"
  );
}

function Lines({ lines }: { lines: string[] }) {
  return (
    <ul>
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

/**
 * Update the open deck from a new Fabrary export: drop it, review what changes, confirm.
 * Nothing is saved before Confirm; a change to a matchup is then reviewed on its own page.
 */
export function UpdateDialog({ deckId, opened, onClose }: Props) {
  const [staged, setStaged] = useState<UpdateOut | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const path = { deck_id: deckId };
  const stage = useMutation(stageUpdateMutation());
  const setSplit = useMutation(setUpdateSplitMutation());
  const confirm = useMutation(confirmUpdateMutation());
  const cancel = useMutation(cancelUpdateMutation());
  const box = useDropBox({
    active: opened && staged === null,
    onChange: () => setFailure(null),
    onError: setFailure,
  });

  async function check(replace: string | null = null) {
    setFailure(null);
    setStale(false);
    try {
      setStaged(await stage.mutateAsync({ path, body: { entries: box.entries, replace } }));
    } catch (error) {
      setFailure(errorMessage(error));
    }
  }

  async function choose(mode: PdfSplitMode) {
    if (staged === null) return;
    setFailure(null);
    try {
      setStaged(
        await setSplit.mutateAsync({ path, body: { draft: staged.draft, split_mode: mode } }),
      );
    } catch (error) {
      setFailure(errorMessage(error));
      setStale(isStale(error));
    }
  }

  async function save() {
    if (staged === null) return;
    setFailure(null);
    try {
      const done = await confirm.mutateAsync({ path, body: { draft: staged.draft } });
      await queryClient.invalidateQueries();
      onClose();
      await navigate(
        done.pending
          ? { to: "/decks/$deckId/review", params: { deckId: String(deckId) } }
          : {
              to: "/decks/$deckId/matchups",
              params: { deckId: String(deckId) },
              state: { updated: done },
            },
      );
    } catch (error) {
      setFailure(errorMessage(error));
      setStale(isStale(error));
    }
  }

  function close() {
    if (staged !== null) cancel.mutate({ query: { draft: staged.draft } });
    onClose();
  }

  const view = staged?.view;
  const busy = stage.isPending || setSplit.isPending || confirm.isPending || box.checking;
  return (
    <Modal opened={opened} onClose={close} title="Update this deck from Fabrary" size="lg">
      {view === undefined || staged === null ? (
        <>
          <Text size="sm" c="dimmed" mb="sm">
            Your matchups, notes and tags stay. You review what changes before anything is saved.
          </Text>
          <DropArea
            box={box}
            title="Drop the registration PDF here"
            hint="or click to choose it. You can also paste the card list."
          />
          <BoxItems box={box} />
          {box.problems.map((problem) => (
            <Alert key={problem} color="yellow" mt="sm">
              {problem}
            </Alert>
          ))}
          {failure !== null && (
            <Alert color="red" mt="sm" role="alert">
              {failure}
            </Alert>
          )}
          <Group justify="flex-end" mt="md">
            <Button variant="default" onClick={close}>
              Cancel
            </Button>
            <Button onClick={() => void check()} disabled={box.items.length === 0} loading={busy}>
              Check update
            </Button>
          </Group>
        </>
      ) : (
        <>
          <Text size="sm" c="dimmed">
            {view.sources} · {view.hero} · {view.format} · nothing is saved until you confirm
          </Text>
          {view.no_changes ? (
            <Alert color="teal" mt="sm">
              No changes. The exports match the deck's approved decklist, name, format and link. No
              new version will be added.
            </Alert>
          ) : (
            <>
              <Text size="sm" c="dimmed" mt="xs">
                If a matchup would change, you review it after confirming.
              </Text>
              {view.changes.length > 0 && <Lines lines={view.changes} />}
              {view.kept_name !== null && (
                <Text size="sm" c="dimmed">
                  Your deck keeps its name "{view.kept_name}".
                </Text>
              )}
              {view.link_warning !== null && (
                <Alert color="yellow" mt="xs">
                  {view.link_warning}
                </Alert>
              )}
              {view.splits.length > 0 && (
                <>
                  <Text fw={600} mt="md">
                    Main and sideboard split
                  </Text>
                  <Radio.Group
                    value={view.splits.find((split) => split.chosen)?.mode}
                    onChange={(mode) => void choose(mode as PdfSplitMode)}
                    aria-label="Main and sideboard split"
                  >
                    {view.splits.map((split) => (
                      <Radio
                        key={split.mode}
                        value={split.mode}
                        label={split.title}
                        description={split.caption}
                        mt="xs"
                      />
                    ))}
                  </Radio.Group>
                  <Text size="sm" fw={600} mt="sm">
                    Differences between the two · {view.differences.length}{" "}
                    {view.differences.length === 1 ? "card" : "cards"}
                  </Text>
                  <Lines lines={view.differences} />
                </>
              )}
              {view.split_kept_note !== null && (
                <Text size="sm" c="dimmed">
                  {view.split_kept_note}
                </Text>
              )}
              <Text fw={600} mt="md">
                Decklist changes
              </Text>
              {view.groups.length === 0 && <Text size="sm">No changes to the decklist.</Text>}
              {view.groups.map((group) => (
                <div key={group.title}>
                  <Text size="sm" fw={600}>
                    {group.title} · {group.lines.length}
                  </Text>
                  <Lines lines={group.lines} />
                </div>
              ))}
            </>
          )}
          {view.notes.length > 0 && (
            <>
              <Text fw={600} mt="md">
                Check these
              </Text>
              {view.notes.map((note) => (
                <Alert key={note} color="yellow" mt="xs">
                  {note}
                </Alert>
              ))}
            </>
          )}
          <details>
            <summary>Import log · {view.log.length} lines: every card of the export</summary>
            <Lines lines={view.log} />
          </details>
          {failure !== null && (
            <Alert color="red" mt="sm" role="alert">
              {failure}
            </Alert>
          )}
          <Group justify="flex-end" mt="md">
            <Button variant="default" onClick={close}>
              Cancel
            </Button>
            {stale && (
              <Button variant="default" onClick={() => void check(staged.draft)} loading={busy}>
                Check again
              </Button>
            )}
            <Button onClick={() => void save()} loading={busy}>
              {view.no_changes ? "Done" : "Confirm update"}
            </Button>
          </Group>
        </>
      )}
    </Modal>
  );
}
