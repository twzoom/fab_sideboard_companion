import { ActionIcon, Button, Checkbox, Group, Select, Text, TextInput } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import {
  addAliasMutation,
  aliasesOptions,
  aliasesQueryKey,
  removeAliasMutation,
  selectAliasMutation,
} from "../client/@tanstack/react-query.gen";
import type { AliasesOut } from "../client/types.gen";

/** Hero aliases: the selected one replaces the hero's name on the Matchups tab, matchup pages and PDF. */
export function AliasesBlock() {
  const queryClient = useQueryClient();
  const { data } = useQuery(aliasesOptions());
  const add = useMutation(addAliasMutation());
  const remove = useMutation(removeAliasMutation());
  const select = useMutation(selectAliasMutation());
  const [hero, setHero] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  if (data === undefined) return null;

  async function change(call: () => Promise<AliasesOut>, done?: () => void) {
    try {
      const saved = await call();
      queryClient.setQueryData(aliasesQueryKey(), saved);
      setProblem(null);
      done?.();
      await queryClient.invalidateQueries();
    } catch (error) {
      setProblem(errorMessage(error));
    }
  }

  return (
    <section>
      <Text c="dimmed" size="xs" tt="uppercase" mt="lg" mb={4}>
        Hero aliases
      </Text>
      <Text size="xs" c="dimmed" mb="xs">
        A hero can have any number of aliases. The one shown as its name replaces the hero's name on
        the Matchups tab, matchup pages and the PDF, for every deck. Any alias helps match a Fabrary
        matchup name when importing, and "mirror" always means the deck's own hero.
      </Text>
      <Group gap="xs" align="flex-end" wrap="nowrap">
        <Select
          aria-label="Hero"
          placeholder="Choose a hero"
          size="xs"
          searchable
          data={data.options}
          value={hero}
          onChange={setHero}
          style={{ flex: 1 }}
        />
        <TextInput
          aria-label="Alias"
          placeholder="Alias"
          size="xs"
          value={name}
          onChange={(event) => setName(event.currentTarget.value)}
          style={{ flex: 1 }}
        />
        <Button
          size="xs"
          disabled={hero === null}
          onClick={() => {
            if (hero !== null)
              void change(
                () => add.mutateAsync({ body: { hero, alias: name } }),
                () => {
                  setHero(null);
                  setName("");
                },
              );
          }}
        >
          Add
        </Button>
      </Group>
      {problem !== null && (
        <Text size="sm" c="red" mt="xs" role="alert">
          {problem}
        </Text>
      )}
      {data.rows.length === 0 && (
        <Text size="sm" c="dimmed" mt="xs">
          No aliases yet.
        </Text>
      )}
      {data.rows.map((row) => (
        <div key={row.hero}>
          <Text size="sm" mt="xs">
            {row.hero}
            {row.in_card_data ? "" : " (not in the card data)"}
          </Text>
          {row.aliases.map((alias) => (
            <Group key={alias} gap="xs" wrap="nowrap" pl="sm">
              <Checkbox
                size="xs"
                label={alias}
                aria-label={`Show ${alias} as the name of ${row.hero}`}
                checked={row.selected === alias}
                onChange={(event) =>
                  void change(() =>
                    select.mutateAsync({
                      body: { hero: row.hero, alias: event.currentTarget.checked ? alias : null },
                    }),
                  )
                }
                style={{ flex: 1 }}
              />
              <ActionIcon
                variant="default"
                size="sm"
                aria-label={`Remove ${alias} from ${row.hero}`}
                onClick={() =>
                  void change(() => remove.mutateAsync({ query: { hero: row.hero, alias } }))
                }
              >
                ×
              </ActionIcon>
            </Group>
          ))}
        </div>
      ))}
    </section>
  );
}
