import { Text, Title } from "@mantine/core";
import type { CSSProperties, ReactNode } from "react";
import classes from "./Frame.module.css";
import { heroColor, initials } from "./hero";
import { useHeroArt } from "./heroArt";
import { BANNER_HEIGHT, bannerCrop, bannerTextStart, portraitCrop } from "./heroCrop";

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
  title: string;
  subtitle: string;
  hero?: string;
  children?: ReactNode;
}

/** The colored band above a page's row: a deck's, or the deck list's. */
export function Banner({ title, subtitle, hero, children }: Props) {
  const art = useHeroArt(hero);
  return (
    <header
      className={classes.header}
      style={
        {
          ...heroStyle(hero),
          "--banner-height": `${BANNER_HEIGHT}px`,
          "--text-start": `${bannerTextStart()}px`,
        } as CSSProperties
      }
      data-art={art !== null ? "" : undefined}
    >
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
}
