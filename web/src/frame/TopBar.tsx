import { Button, Indicator, Select } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useState } from "react";
import { cardDataOptions, decksOptions } from "../client/@tanstack/react-query.gen";
import { AboutDialog } from "./AboutDialog";
import classes from "./Frame.module.css";
import { LinkButton } from "./links";
import { SettingsPanel } from "./SettingsPanel";
import { useDeckTab } from "./tabs";
import { useCardUpdate } from "./useCardUpdate";

/** Leads to Decks from everywhere and, on a deck's pages, switches decks. */
export function TopBar({ ready }: { ready: boolean }) {
  const { deckId } = useParams({ strict: false });
  const [settings, setSettings] = useState(false);
  const [about, setAbout] = useState(false);
  const update = useCardUpdate(settings);
  const { data: cardData } = useQuery({ ...cardDataOptions(), enabled: ready });
  return (
    <div className={classes.top}>
      <Link to="/decks" className={classes.home}>
        FaB Sideboard Companion
      </Link>
      <LinkButton to="/decks" variant="default" size="xs">
        Decks
      </LinkButton>
      {ready && deckId !== undefined && <DeckSwitch deckId={deckId} />}
      <div className={classes.right}>
        {ready && (
          <Indicator
            disabled={cardData?.summary == null && !update.running}
            size={8}
            color="yellow"
            processing={update.running}
          >
            <Button variant="default" size="xs" onClick={() => setSettings(true)}>
              Settings
            </Button>
          </Indicator>
        )}
        <Button variant="default" size="xs" onClick={() => setAbout(true)}>
          About
        </Button>
      </div>
      {ready && (
        <SettingsPanel opened={settings} onClose={() => setSettings(false)} update={update} />
      )}
      <AboutDialog opened={about} onClose={() => setAbout(false)} />
    </div>
  );
}

function DeckSwitch({ deckId }: { deckId: string }) {
  const { data } = useQuery(decksOptions());
  const navigate = useNavigate();
  const tab = useDeckTab();
  if (data === undefined) return null;
  return (
    <Select
      aria-label="Switch deck"
      size="xs"
      w={280}
      allowDeselect={false}
      placeholder="Choose a deck"
      data={data.map((deck) => ({ value: String(deck.deck_id), label: deck.name }))}
      value={deckId}
      onChange={(value) => {
        if (value !== null) void navigate({ to: tab, params: { deckId: value } });
      }}
    />
  );
}
