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

/** The full banner's height in px, as the deck and decks lists draw it (`.header` in `Frame.module.css` reads it as `--banner-height`). */
export const BANNER_HEIGHT = 165;

/** The height of the banner on a deck's pages, which also holds its tabs (owner decision). */
export const DECK_BANNER_HEIGHT = 104;

/** The decks page's scene image: its pixel size (`decksBanner.jpg`). */
const SCENE_SIZE = { width: 2816, height: 352 };

/**
 * The width in px of the scene at the banner's height. The scene starts at the banner's left edge
 * and ends here; in a narrower window its middle shows (it is centered in its layer), with the
 * edges faded at the cuts. The image is never stretched past this.
 */
export const SCENE_WIDTH = Math.round((BANNER_HEIGHT * SCENE_SIZE.width) / SCENE_SIZE.height);

/**
 * The banner art is sized by the banner's height, never by the window's width, so it stays sharp
 * at any window size. These four values are the same for every hero; the "Banner" section of the
 * focus review page (`scripts/hero_focus_review.py`) shows them live and prints new ones.
 */

/** How many times the banner's height the art is drawn (the art is 314 px high). */
export const BANNER_ZOOM = 1.5;

/** How much of the art's width shows, as a fraction: the art's left side fades out anyway. */
export const BANNER_SHOW = 0.85;

/** Where in the shown art, from its left, the face is put, as a fraction. */
export const BANNER_FACE_X = 0.55;

/** Where in the banner, from its top, the face is put, as a fraction. */
export const BANNER_FACE_Y = 0.45;

/** How much of the art's width the title overlaps, as a fraction (owner decision: 10 to 20%). */
export const BANNER_OVERLAP = 0.15;

/** Height over width of the art. */
export const ART_RATIO = 314 / 422;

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

/** The width in px of the banner's art layer: the art's own width, as much of it as shows. */
export function bannerArtWidth(banner = BANNER_HEIGHT): number {
  return Math.round(((BANNER_ZOOM * banner) / ART_RATIO) * BANNER_SHOW);
}

/** Where the banner's text starts, in px: just inside the art's right edge. */
export function bannerTextStart(banner = BANNER_HEIGHT): number {
  return Math.round(bannerArtWidth(banner) * (1 - BANNER_OVERLAP));
}

/** The banner's art layer: pinned to the left, sized by the banner's height, face in place. */
export function bannerCrop(focus: Focus, banner = BANNER_HEIGHT): CSSProperties {
  const height = BANNER_ZOOM * banner;
  return {
    width: `${bannerArtWidth(banner)}px`,
    backgroundSize: `auto ${Math.round(height)}px`,
    backgroundPosition: `${centerPercent(focus.x, 1 / BANNER_SHOW, BANNER_FACE_X)}% ${centerPercent(
      focus.y,
      BANNER_ZOOM,
      BANNER_FACE_Y,
    )}%`,
  };
}
