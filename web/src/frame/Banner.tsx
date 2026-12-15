import { Text, Title, useComputedColorScheme } from "@mantine/core";
import type { CSSProperties, ReactNode } from "react";
import classes from "./Frame.module.css";
import { heroColor, initials } from "./hero";
import { useHeroArt } from "./heroArt";
import { BANNER_HEIGHT, bannerCrop, bannerTextStart, portraitCrop, SCENE_WIDTH } from "./heroCrop";

/** The CSS variable of a hero's color; without a hero, the app's own. */
export function heroStyle(hero?: string): CSSProperties {
  const color = hero === undefined ? "#3a2f1c" : heroColor(hero);
  return { "--hero-color": color } as CSSProperties;
}

/** A hero's round portrait; the initials while it has no art (or the art is not loaded). */
export function Face({ hero }: { hero: string }) {
  const art = useHeroArt(hero);
  if (art === null) {
    return (
      <span className={classes.face} style={heroStyle(hero)} aria-hidden>
        {initials(hero)}
      </span>
    );
  }
  return (
    <span
      className={`${classes.face} ${classes.portrait}`}
      style={{
        ...heroStyle(hero),
        backgroundImage: `url("${art.url}")`,
        ...portraitCrop(art.focus),
      }}
      data-art
      aria-hidden
    />
  );
}

interface Props {
  title: ReactNode;
  subtitle: string;
  hero?: string;
  /** An image per scheme for the whole banner instead of a hero's art (the decks page's own). */
  scene?: { dark: string; light: string };
  /** Buttons in a strip below; with it the banner has its own rounded border (a list's). */
  footer?: ReactNode;
  children?: ReactNode;
}

/**
 * The colored band of a deck's page, and of each deck in the deck list (`footer`), or the deck
 * list's own (`scene`). One component, so a change to the look shows in all of them.
 */
export function Banner({ title, subtitle, hero, scene, footer, children }: Props) {
  const scheme = useComputedColorScheme("dark", { getInitialValueInEffect: false });
  const art = useHeroArt(hero);
  const header = (
    <header
      className={classes.header}
      style={
        {
          ...heroStyle(hero),
          "--banner-height": `${BANNER_HEIGHT}px`,
          "--text-start": `${bannerTextStart()}px`,
          "--scene-width": `${SCENE_WIDTH}px`,
        } as CSSProperties
      }
      data-art={art !== null ? "" : undefined}
      data-scene={scene !== undefined ? "" : undefined}
    >
      {scene !== undefined && (
        <div
          className={classes.scene}
          style={{ backgroundImage: `url("${scene[scheme]}")` }}
          data-banner-scene
          aria-hidden
        />
      )}
      {art !== null && (
        <div
          className={classes.art}
          style={{ backgroundImage: `url("${art.url}")`, ...bannerCrop(art.focus) }}
          data-banner-art
          aria-hidden
        />
      )}
      <div>
        <Title order={1} size={34}>
          {title}
        </Title>
        <Text size="lg" c="dimmed">
          {subtitle}
        </Text>
        {children}
      </div>
    </header>
  );
  if (footer === undefined) return header;
  return (
    <div className={classes.framed}>
      {header}
      <div className={classes.footer}>{footer}</div>
    </div>
  );
}
