import {
  Drawer,
  NumberInput,
  SegmentedControl,
  Switch,
  Text,
  Title,
  useMantineColorScheme,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { errorMessage } from "../api";
import {
  saveSettingsMutation,
  settingsOptions,
  settingsQueryKey,
} from "../client/@tanstack/react-query.gen";
import type { ColorWarningModel, SettingsModel } from "../client/types.gen";
import { AliasesBlock } from "./AliasesBlock";
import { CardDataBlock } from "./CardDataBlock";
import type { CardUpdate } from "./useCardUpdate";

/** The saves of the settings: they run in turn, so an older one never lands last. */
const SAVES = "settings-save";

type Color = "red" | "yellow" | "blue";
const COLORS: { key: Color; label: string }[] = [
  { key: "red", label: "Red" },
  { key: "yellow", label: "Yellow" },
  { key: "blue", label: "Blue" },
];

interface Props {
  opened: boolean;
  onClose: () => void;
  update: CardUpdate;
}

/** The app-wide settings, card data and hero aliases; every change saves at once. */
export function SettingsPanel({ opened, onClose, update }: Props) {
  return (
    <Drawer
      opened={opened}
      onClose={onClose}
      position="right"
      closeButtonProps={{ "aria-label": "Close settings" }}
      size={460}
      title={<Title order={2}>Settings</Title>}
    >
      <Settings />
      <CardDataBlock update={update} onNavigate={onClose} />
      <AliasesBlock />
    </Drawer>
  );
}

function Settings() {
  const queryClient = useQueryClient();
  const { data: stored } = useQuery(settingsOptions());
  // The settings with every change made here, until they are fetched after the last save: an
  // answer that is older than a change never takes its place.
  const [draft, setDraft] = useState<SettingsModel | null>(null);
  const latest = useRef<SettingsModel | null>(null);
  const data = draft ?? stored;
  const save = useMutation({
    ...saveSettingsMutation(),
    mutationKey: [SAVES],
    scope: { id: SAVES },
  });
  const [problem, setProblem] = useState<string | null>(null);
  const { colorScheme, setColorScheme } = useMantineColorScheme();
  if (data === undefined) return null;

  /**
   * Saves `patch` on the latest settings. The change shows at once (a quick second change
   * builds on it); every query is refetched after the last save, as the screens behind the panel
   * show these settings (unreleased heroes, pitch notes), and after a refusal, to show
   * what is stored.
   */
  async function change(patch: Partial<SettingsModel>) {
    const now = latest.current ?? data;
    if (now === undefined) return;
    const next = { ...now, ...patch };
    latest.current = next;
    setDraft(next);
    // For a panel closed and opened again before the save is answered.
    queryClient.setQueryData(settingsQueryKey(), next);
    try {
      await save.mutateAsync({ body: next });
      setProblem(null);
    } catch (error) {
      setProblem(errorMessage(error));
    }
    if (queryClient.isMutating({ mutationKey: [SAVES] }) > 0) return;
    await queryClient.invalidateQueries();
    if (latest.current !== next) return;
    latest.current = null;
    setDraft(null);
  }

  function color(key: Color, patch: Partial<ColorWarningModel>) {
    const now = latest.current ?? data;
    if (now !== undefined) void change({ [key]: { ...now[key], ...patch } });
  }

  return (
    <section>
      <Text c="dimmed" size="xs" tt="uppercase" mt="md" mb={4}>
        Color scheme
      </Text>
      <SegmentedControl
        aria-label="Color scheme"
        data={[
          { value: "auto", label: "System" },
          { value: "light", label: "Light" },
          { value: "dark", label: "Dark" },
        ]}
        value={colorScheme}
        onChange={(value) => setColorScheme(value as "auto" | "light" | "dark")}
      />
      <Text c="dimmed" size="xs" tt="uppercase" mt="lg" mb={4}>
        Display
      </Text>
      <Switch
        label="Show unreleased heroes"
        description="They get their own list on each deck's Matchups tab."
        checked={data.show_unreleased}
        onChange={(event) => void change({ show_unreleased: event.currentTarget.checked })}
      />
      <Text c="dimmed" size="xs" tt="uppercase" mt="lg" mb={4}>
        Pitch counts
      </Text>
      <Switch
        label="Note pitch count changes"
        checked={data.pitch_warning_enabled}
        onChange={(event) => void change({ pitch_warning_enabled: event.currentTarget.checked })}
      />
      {COLORS.map(({ key, label }) => (
        <div key={key} style={{ display: "flex", gap: 12, alignItems: "center", marginTop: 8 }}>
          <Switch
            label={label}
            disabled={!data.pitch_warning_enabled}
            checked={data[key].enabled}
            onChange={(event) => color(key, { enabled: event.currentTarget.checked })}
            w={110}
          />
          <NumberInput
            aria-label={`${label} threshold (cards)`}
            size="xs"
            w={80}
            min={1}
            max={1000}
            allowDecimal={false}
            allowNegative={false}
            clampBehavior="strict"
            disabled={!data.pitch_warning_enabled}
            value={data[key].threshold}
            onChange={(value) => {
              if (typeof value === "number" && value >= 1) color(key, { threshold: value });
            }}
          />
          <Text size="xs" c="dimmed">
            cards
          </Text>
        </div>
      ))}
      <Text size="xs" c="dimmed" mt="xs">
        An enabled color adds an info note when its match-deck count differs from the default
        configuration by at least the threshold. Applies to every deck.
      </Text>
      <Text c="dimmed" size="xs" tt="uppercase" mt="lg" mb={4}>
        Matchups
      </Text>
      <Switch
        label="Archive illegal heroes automatically"
        description="Otherwise a card data update only suggests it. The PDF's pitch and needs-attention marker are on the Print tab."
        checked={data.auto_archive}
        onChange={(event) => void change({ auto_archive: event.currentTarget.checked })}
      />
      {problem !== null && (
        <Text size="sm" c="red" mt="sm" role="alert">
          {problem}
        </Text>
      )}
    </section>
  );
}
