import type { CSSProperties } from "react";

/** A hero's face: fractions of its art, from the top left. */
export interface Focus {
  x: number;
  y: number;
}

/**
 * How many times wider than its round window the art is drawn in a portrait.
 * Keep it equal to `PORTRAIT_ZOOM` in `scripts/hero_focus_review.py`, whose preview shows
 * the owner what is drawn here.
 */
export const PORTRAIT_ZOOM = 2.4;

/** How many times wider than the banner its art is drawn. */
export const BANNER_ZOOM = 1.3;

/** Height over width of the art. */
export const ART_RATIO = 314 / 422;

/** Where on the banner (from the left) the face is put, as a fraction: right of the text. */
export const BANNER_FACE_AT = 0.72;

/**
 * The `background-position` percentage that puts fraction `f` of a layer `ratio` times the size
 * of its box at fraction `at` of the box, kept inside the layer (the art never shows an edge).
 *
 * A position of p% puts the layer's p% at the box's p%, so the offset is p * (box - layer); solving
 * `at * box - f * layer` for p gives `(at - f * ratio) / (1 - ratio)`.
 */
export function centerPercent(f: number, ratio: number, at = 0.5): number {
  const p = (at - f * ratio) / (1 - ratio);
  return 100 * Math.min(1, Math.max(0, p));
}

/** The background of a round portrait: the art zoomed in, the face in the middle. */
export function portraitCrop(focus: Focus): CSSProperties {
  return {
    backgroundSize: `${PORTRAIT_ZOOM * 100}% auto`,
    backgroundPosition: `${centerPercent(focus.x, PORTRAIT_ZOOM)}% ${centerPercent(
      focus.y,
      PORTRAIT_ZOOM * ART_RATIO,
    )}%`,
  };
}

/**
 * The banner's art layer. Across, the face goes to `BANNER_FACE_AT`; down, the band is as high
 * as the page's own rule says, so `Frame.module.css` (`.art`) centers the face with `--focus-y`.
 */
export function bannerCrop(focus: Focus): CSSProperties {
  return {
    backgroundSize: `${BANNER_ZOOM * 100}% auto`,
    backgroundPositionX: `${centerPercent(focus.x, BANNER_ZOOM, BANNER_FACE_AT)}%`,
    "--focus-y": String(focus.y),
  } as CSSProperties;
}
