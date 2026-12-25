import { Alert, Button, Group, Modal, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useState } from "react";
import { errorMessage } from "../api";
import { sharedRulesOptions } from "../client/@tanstack/react-query.gen";
import type { OfferOut, SharedRuleOut } from "../client/types.gen";
import { GroupsPanel } from "./GroupsPanel";
import { ImportBanner } from "./ImportBanner";
import matchupClasses from "./Matchups.module.css";
import { RuleEditDialog } from "./RuleEditDialog";
import classes from "./SharedRules.module.css";
import { SuggestionLine } from "./SuggestionLine";
import { SuggestionPreview } from "./SuggestionPreview";
import { UpdateBanner } from "./UpdateBanner";
import { offersShown, useDismissed } from "./useDismissed";
import { useSharedRuleEdits } from "./useSharedRules";
import { ViewToggle } from "./ViewToggle";

function Reach({ rule }: { rule: SharedRuleOut }) {
  const on = rule.reach.filter((r) => r.on).length;
  return (
    <Text size="xs" c="dimmed">
      {rule.condition}
      {rule.reach.length > 0 && ` · on in ${on} of ${rule.reach.length}`}
    </Text>
  );
}

/**
 * The matchups tab's third view: the rule suggestions, the deck's shared rules in the order
 * they apply, and the opponent groups.
 */
export function SharedRules() {
  const { deckId } = useParams({ from: "/decks/$deckId" });
  const id = Number(deckId);
  const query = useQuery(sharedRulesOptions({ path: { deck_id: id } }));
  const edits = useSharedRuleEdits(id);
  const { dismissed, dismiss, restore } = useDismissed(id);
  const [error, setError] = useState<unknown>(undefined);
  const [previewing, setPreviewing] = useState<OfferOut | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<SharedRuleOut | null>(null);
  const page = query.data;
  function move(ruleId: string, step: -1 | 1) {
    setError(undefined);
    edits.move(ruleId, step).catch(setError);
  }
  const shown = page?.suggestions.filter((s) => offersShown(s, dismissed).length > 0) ?? [];
  // Also a suggestion with one of its two ways dismissed: "show them again" brings it back.
  const hidden =
    page?.suggestions.filter((s) => offersShown(s, dismissed).length < s.offers.length).length ?? 0;
  const editRule = page?.rules.find((r) => r.rule_id === editing);

  return (
    <div className={matchupClasses.screen}>
      <div className={matchupClasses.banner}>
        <ImportBanner deckId={id} />
        <UpdateBanner deckId={id} />
      </div>
      <div className={matchupClasses.viewToggle}>
        <ViewToggle deckId={id} value="rules" />
      </div>
      {query.error !== null && page === undefined && (
        <Alert color="red" m="md" role="alert">
          {errorMessage(query.error)}
        </Alert>
      )}
      {page !== undefined && (
        <div className={classes.page}>
          <section className={classes.main} aria-label="Shared rules">
            <Text fw={600} mb={6}>
              Suggestions
            </Text>
            {shown.length === 0 && (
              <Text size="sm" c="dimmed" mb="sm">
                No suggestions right now.
              </Text>
            )}
            {shown.map((suggestion) => (
              <SuggestionLine
                key={suggestion.offers[0]?.key}
                suggestion={suggestion}
                dismissed={dismissed}
                onPreview={setPreviewing}
                onDismiss={dismiss}
              />
            ))}
            {hidden > 0 && (
              <Text size="xs" c="dimmed">
                {hidden} dismissed ·{" "}
                <Button variant="subtle" size="compact-xs" onClick={restore}>
                  show them again
                </Button>
              </Text>
            )}

            <Text fw={600} mt="lg">
              Shared rules
            </Text>
            <Text size="xs" c="dimmed" mb={6}>
              Applied in this order, before each matchup's own changes. Later rules win when two
              touch the same card.
            </Text>
            {page.rules.length === 0 && (
              <Text size="sm" c="dimmed">
                No shared rules yet. Use a swap in more matchups, or accept a suggestion.
              </Text>
            )}
            {page.rules.map((rule, index) => (
              <div key={rule.rule_id} className={classes.rule}>
                <Group gap={2} wrap="nowrap">
                  <Button
                    size="compact-xs"
                    variant="default"
                    aria-label={`Move ${rule.title} up`}
                    disabled={index === 0 || edits.pending}
                    onClick={() => move(rule.rule_id, -1)}
                  >
                    ▲
                  </Button>
                  <Button
                    size="compact-xs"
                    variant="default"
                    aria-label={`Move ${rule.title} down`}
                    disabled={index === page.rules.length - 1 || edits.pending}
                    onClick={() => move(rule.rule_id, 1)}
                  >
                    ▼
                  </Button>
                </Group>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <Text size="sm">{rule.title}</Text>
                  <Reach rule={rule} />
                </div>
                <Button
                  size="compact-sm"
                  variant="default"
                  aria-label={`Edit ${rule.title}`}
                  onClick={() => setEditing(rule.rule_id)}
                >
                  Edit
                </Button>
                <Button
                  size="compact-sm"
                  variant="subtle"
                  color="red"
                  aria-label={`Delete ${rule.title}`}
                  onClick={() => setDeleting(rule)}
                >
                  Delete
                </Button>
              </div>
            ))}
            {error !== undefined && (
              <Alert color="red" mt="sm" role="alert">
                {errorMessage(error)}
              </Alert>
            )}
          </section>
          <aside className={classes.side} aria-label="Opponent groups">
            <GroupsPanel page={page} edits={edits} />
          </aside>
        </div>
      )}
      {previewing !== null && (
        <SuggestionPreview
          deckId={id}
          offer={previewing}
          edits={edits}
          onClose={() => setPreviewing(null)}
        />
      )}
      {page !== undefined && editRule !== undefined && (
        <RuleEditDialog
          deckId={id}
          rule={editRule}
          page={page}
          edits={edits}
          onClose={() => setEditing(null)}
        />
      )}
      <Modal opened={deleting !== null} onClose={() => setDeleting(null)} title="Delete this rule?">
        <Text size="sm">
          {deleting?.title} is removed from every matchup. Matchups keep their own changes.
        </Text>
        <Group justify="flex-end" mt="md">
          <Button variant="default" onClick={() => setDeleting(null)}>
            Cancel
          </Button>
          <Button
            color="red"
            onClick={() => {
              if (deleting === null) return;
              setError(undefined);
              edits.remove(deleting.rule_id).then(() => setDeleting(null), setError);
            }}
          >
            Delete rule
          </Button>
        </Group>
      </Modal>
    </div>
  );
}
