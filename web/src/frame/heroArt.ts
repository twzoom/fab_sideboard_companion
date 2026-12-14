import { useQuery } from "@tanstack/react-query";
import { heroArtOptions } from "../client/@tanstack/react-query.gen";
import type { Focus } from "./heroCrop";

/** A hero's art: where to get it and where the face is. */
export interface HeroArt {
  url: string;
  focus: Focus;
}

const ONE_HOUR = 60 * 60 * 1000;

/**
 * The art of `hero`, or `null` while the list loads, when the API has none for it, or when the
 * call fails: the caller then draws the hero's initials.
 */
export function useHeroArt(hero: string | undefined): HeroArt | null {
  const { data } = useQuery({ ...heroArtOptions(), staleTime: ONE_HOUR });
  const found = hero === undefined ? undefined : data?.find((art) => art.hero === hero);
  if (hero === undefined || found === undefined) return null;
  return {
    url: `/api/heroes/art/${encodeURIComponent(hero)}`,
    focus: { x: found.x, y: found.y },
  };
}
