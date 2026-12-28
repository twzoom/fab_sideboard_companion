import { Button, Group, Text, Title } from "@mantine/core";
import { useState } from "react";
import type { CombinedTagOut, RankingRowOut, TagsOut } from "../client/types.gen";
import { CombinedTagDialog } from "./CombinedTagDialog";
import classes from "./Deck.module.css";
import { FormulaText, tagLabels } from "./FormulaText";
import { cardText } from "./NewCards";

/** A longer list of cards is cut; the card order shows them all. */
const SHOWN_CARDS = 5;

function cardNames(rows: RankingRowOut[]): string {
  const shown = rows.length > SHOWN_CARDS ? rows.slice(0, SHOWN_CARDS - 1) : rows;
  const names = shown.map((row) => cardText(row.key));
  if (shown.length < rows.length) names.push(`and ${rows.length - shown.length} more`);
  return names.join(", ");
}

/** The combined tags: what each is made of, its cards now, and the way to change it. */
export function CombinedTags({
  deckId,
  tags,
  onOrder,
}: {
  deckId: number;
  tags: TagsOut;
  /** Open the order of a tag's cards. */
  onOrder: (tag: string) => void;
}) {
  const [open, setOpen] = useState<CombinedTagOut | "new" | null>(null);
  const labels = tagLabels(tags);
  return (
    <section aria-label="Combined tags">
      <div className={classes.combinedTitle}>
        <Title order={4} size="sm" c="dimmed">
          Combined tags
        </Title>
        <Button size="compact-sm" variant="subtle" onClick={() => setOpen("new")}>
          + New combined tag
        </Button>
      </div>
      {tags.combined.map((tag) => {
        const rows = tags.rankings.find((r) => r.tag === tag.name)?.rows ?? [];
        return (
          <div key={tag.name} className={classes.combined}>
            <Group justify="space-between" wrap="nowrap">
              <Text fw={600} size="sm" style={{ overflowWrap: "anywhere" }}>
                {tag.name}
              </Text>
              <Group gap={4} wrap="nowrap" style={{ flex: "none" }}>
                <Button
                  variant="default"
                  size="compact-sm"
                  aria-label={`Order of ${tag.name}`}
                  disabled={rows.length === 0}
                  onClick={() => onOrder(tag.name)}
                >
                  {rows.length === 1 ? "1 card" : `${rows.length} cards`}
                </Button>
                <Button
                  variant="subtle"
                  size="compact-sm"
                  aria-label={`Edit ${tag.name}`}
                  onClick={() => setOpen(tag)}
                >
                  Edit
                </Button>
              </Group>
            </Group>
            <div className={classes.formula}>
              <FormulaText formula={tag.formula} labels={labels} />
            </div>
            {rows.length > 0 && (
              <Text size="xs" c="dimmed">
                {cardNames(rows)}
              </Text>
            )}
            {tag.missing.length > 0 && (
              <Text size="xs" c="var(--app-warn)">
                No card has the {tag.missing.length === 1 ? "tag" : "tags"}{" "}
                {tag.missing.map((option) => option.label).join(", ")} now.
              </Text>
            )}
          </div>
        );
      })}
      {open !== null && (
        <CombinedTagDialog
          deckId={deckId}
          tags={tags}
          tag={open === "new" ? null : open}
          onClose={() => setOpen(null)}
        />
      )}
    </section>
  );
}
