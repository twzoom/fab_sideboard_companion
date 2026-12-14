import { Anchor, Modal, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { aboutOptions } from "../client/@tanstack/react-query.gen";

const LINK = /\[([^\]]+)\]\((https:\/\/[^)\s]+)\)/g;

/** The credit's `[text](https://…)` links as links, the rest as text. */
function withLinks(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  let from = 0;
  for (const found of text.matchAll(LINK)) {
    parts.push(text.slice(from, found.index));
    parts.push(
      <Anchor key={found.index} href={found[2]} target="_blank" rel="noreferrer noopener">
        {found[1]}
      </Anchor>,
    );
    from = found.index + found[0].length;
  }
  parts.push(text.slice(from));
  return parts;
}

/** The notice Legend Story Studios asks of third-party apps, and the art and icon credits. */
export function AboutDialog({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { data } = useQuery({ ...aboutOptions(), enabled: opened });
  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title="About"
      closeButtonProps={{ "aria-label": "Close about" }}
    >
      {data !== undefined && (
        <>
          <Text size="sm" mb="md">
            {data.notice}
          </Text>
          <Text size="sm" mb="md">
            {data.art_credit}
          </Text>
          <Text size="sm" c="dimmed">
            {withLinks(data.credit)}
          </Text>
        </>
      )}
    </Modal>
  );
}
