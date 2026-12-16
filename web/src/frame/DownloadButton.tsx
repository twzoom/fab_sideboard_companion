import { Button, CloseButton, Group, Popover, Text } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { errorMessage } from "../api";
import { printViewOptions, printViewQueryKey } from "../client/@tanstack/react-query.gen";
import { client } from "../client/client.gen";
import { downloadPdf } from "../screens/downloadPdf";
import { countText } from "../screens/Print";
import { saveSettingsNow } from "../screens/usePrintSettings";

/**
 * The deck's one "Download PDF", beside the tabs. Disabled with the reason as its tooltip when
 * nothing can print; without the PDF libraries it opens the Print tab, which installs them.
 */
export function DownloadButton({ deckId, deckName }: { deckId: number; deckName: string }) {
  const path = { deck_id: deckId };
  const view = useQuery(printViewOptions({ path }));
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [downloading, setDownloading] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  // The button stays on screen while the deck is edited, so every change sent to the app asks
  // again what can print.
  useEffect(() => {
    const id = client.interceptors.response.use((response, request) => {
      if (request.method !== "GET") {
        void queryClient.invalidateQueries({
          queryKey: printViewQueryKey({ path: { deck_id: deckId } }),
        });
      }
      return response;
    });
    return () => client.interceptors.response.eject(id);
  }, [deckId, queryClient]);

  let reason: string | null = null;
  if (view.error !== null) reason = errorMessage(view.error);
  else if (view.data !== undefined) {
    if (view.data.message !== null) reason = view.data.message;
    else if (view.data.matchups === 0) reason = countText(view.data);
  }

  async function download() {
    setProblem(null);
    if (view.data?.unavailable != null) {
      void navigate({ to: "/decks/$deckId/print", params: { deckId: String(deckId) } });
      return;
    }
    setDownloading(true);
    try {
      await saveSettingsNow();
      setProblem(await downloadPdf(deckId, deckName));
    } catch {
      setProblem(errorMessage(undefined));
    }
    setDownloading(false);
  }

  return (
    <Popover opened={problem !== null} position="bottom-end" width={280} shadow="md">
      <Popover.Target>
        <Button
          size="xs"
          loading={downloading}
          disabled={view.data === undefined || reason !== null}
          title={reason ?? undefined}
          onClick={() => void download()}
        >
          Download PDF
        </Button>
      </Popover.Target>
      <Popover.Dropdown>
        <Group wrap="nowrap" align="flex-start" justify="space-between">
          <Text size="sm" c="red" role="alert">
            {problem}
          </Text>
          <CloseButton size="sm" aria-label="Dismiss" onClick={() => setProblem(null)} />
        </Group>
      </Popover.Dropdown>
    </Popover>
  );
}
