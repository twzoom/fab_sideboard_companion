import { Button, Group, Select, Text, TextInput } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorMessage } from "../api";
import {
  nicknamesOptions,
  nicknamesQueryKey,
  removeNicknameMutation,
  saveNicknameMutation,
} from "../client/@tanstack/react-query.gen";

/** Hero nicknames: a nickname replaces the hero's name on the Matchups tab, matchup pages and PDF. */
export function NicknamesBlock() {
  const queryClient = useQueryClient();
  const { data } = useQuery(nicknamesOptions());
  const save = useMutation(saveNicknameMutation());
  const remove = useMutation(removeNicknameMutation());
  const [hero, setHero] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState<string | null>(null);
  if (data === undefined) return null;

  async function store(target: string, nickname: string, done: () => void) {
    try {
      const saved = await save.mutateAsync({ body: { hero: target, nickname } });
      queryClient.setQueryData(nicknamesQueryKey(), saved);
      setProblem(null);
      done();
      await queryClient.invalidateQueries();
    } catch (error) {
      setProblem(errorMessage(error));
    }
  }

  async function drop(target: string) {
    try {
      const saved = await remove.mutateAsync({ query: { hero: target } });
      queryClient.setQueryData(nicknamesQueryKey(), saved);
      setProblem(null);
      await queryClient.invalidateQueries();
    } catch (error) {
      setProblem(errorMessage(error));
    }
  }

  return (
    <section>
      <Text c="dimmed" size="xs" tt="uppercase" mt="lg" mb={4}>
        Hero nicknames
      </Text>
      <Text size="xs" c="dimmed" mb="xs">
        A nickname replaces the hero's name on the Matchups tab, matchup pages and the PDF, for
        every deck.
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
          aria-label="Nickname"
          placeholder="Nickname"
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
              void store(hero, name, () => {
                setHero(null);
                setName("");
              });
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
          No nicknames yet.
        </Text>
      )}
      {data.rows.map((row) => (
        <Group key={row.hero} gap="xs" mt="xs" wrap="nowrap">
          <Text size="sm" style={{ flex: 1 }}>
            {row.hero}
            {row.in_card_data ? "" : " (not in the card data)"}
          </Text>
          <TextInput
            aria-label={`Nickname of ${row.hero}`}
            size="xs"
            w={140}
            value={edits[row.hero] ?? row.nickname}
            onChange={(event) => setEdits({ ...edits, [row.hero]: event.currentTarget.value })}
            onBlur={() => {
              const edited = edits[row.hero];
              if (edited === undefined || edited === row.nickname) return;
              void store(row.hero, edited, () => {
                const { [row.hero]: _, ...rest } = edits;
                setEdits(rest);
              });
            }}
          />
          <Button size="xs" variant="default" onClick={() => void drop(row.hero)}>
            Remove
          </Button>
        </Group>
      ))}
    </section>
  );
}
