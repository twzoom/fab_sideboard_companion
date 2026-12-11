import { Text, Title } from "@mantine/core";
import type { CSSProperties, ReactNode } from "react";
import classes from "./Frame.module.css";
import { heroColor, initials } from "./hero";

/** The CSS variable of a hero's color; without a hero, the app's own. */
export function heroStyle(hero?: string): CSSProperties {
  const color = hero === undefined ? "#3a2f1c" : heroColor(hero);
  return { "--hero-color": color } as CSSProperties;
}

export function Face({ hero }: { hero: string }) {
  return (
    <span className={classes.face} style={heroStyle(hero)} aria-hidden>
      {initials(hero)}
    </span>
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
  return (
    <header className={classes.header} style={heroStyle(hero)}>
      {hero !== undefined && <Face hero={hero} />}
      <div>
        <Title order={1} size={22}>
          {title}
        </Title>
        <Text size="sm" c="dimmed">
          {subtitle}
        </Text>
        {children}
      </div>
    </header>
  );
}
