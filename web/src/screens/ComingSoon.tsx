import { Text } from "@mantine/core";

/** Stands in for a screen that is not built yet. */
export function ComingSoon({ what }: { what: string }) {
  return <Text c="dimmed">{what}: not in the new app yet. Use the current app (just run).</Text>;
}
