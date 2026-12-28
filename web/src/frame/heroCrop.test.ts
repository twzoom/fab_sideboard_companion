import { describe, expect, test } from "vitest";
import {
  ART_RATIO,
  BANNER_FACE_X,
  BANNER_FACE_Y,
  BANNER_HEIGHT,
  BANNER_OVERLAP,
  BANNER_SHOW,
  BANNER_ZOOM,
  bannerArtWidth,
  bannerCrop,
  bannerTextStart,
  centerPercent,
  DECK_BANNER_HEIGHT,
  PORTRAIT_ZOOM,
  portraitCrop,
} from "./heroCrop";

/** Where fraction `f` of a layer of `ratio` boxes lands in the box, from its position in %. */
function landing(f: number, ratio: number, percent: number): number {
  return (percent / 100) * (1 - ratio) + f * ratio;
}

describe("centerPercent", () => {
  test.each([0.3, 0.45, 0.6])("puts the point %s in the middle of the window", (f) => {
    expect(landing(f, 2.4, centerPercent(f, 2.4))).toBeCloseTo(0.5);
  });

  test("puts the point where asked", () => {
    expect(landing(0.55, 1.3, centerPercent(0.55, 1.3, 0.72))).toBeCloseTo(0.72);
  });

  test("keeps the art inside the window at every edge", () => {
    expect(centerPercent(0, 2.4)).toBe(0);
    expect(centerPercent(1, 2.4)).toBe(100);
    expect(centerPercent(0.02, 1.3, 0.72)).toBeGreaterThanOrEqual(0);
    expect(centerPercent(0.98, 1.3, 0.1)).toBeLessThanOrEqual(100);
  });
});

describe("portraitCrop", () => {
  test("zooms the art and centers the face across and down", () => {
    const crop = portraitCrop({ x: 0.45, y: 0.29 });
    expect(crop.backgroundSize).toBe(`${PORTRAIT_ZOOM * 100}% auto`);
    const [x, y] = String(crop.backgroundPosition)
      .split(" ")
      .map((part) => Number.parseFloat(part));
    expect(landing(0.45, PORTRAIT_ZOOM, x as number)).toBeCloseTo(0.5);
    expect(landing(0.29, PORTRAIT_ZOOM * ART_RATIO, y as number)).toBeCloseTo(0.5);
  });

  test("a face at the left edge is clamped, not shown as empty space", () => {
    const crop = portraitCrop({ x: 0.02, y: 0.5 });
    expect(Number.parseFloat(String(crop.backgroundPosition))).toBe(0);
  });
});

describe("bannerCrop", () => {
  test("sizes the art by the banner's height and puts the face in place", () => {
    const crop = bannerCrop({ x: 0.6, y: 0.5 });
    expect(crop.backgroundSize).toBe(`auto ${Math.round(BANNER_ZOOM * BANNER_HEIGHT)}px`);
    const [x, y] = String(crop.backgroundPosition)
      .split(" ")
      .map((part) => Number.parseFloat(part));
    expect(landing(0.6, 1 / BANNER_SHOW, x as number)).toBeCloseTo(BANNER_FACE_X);
    expect(landing(0.5, BANNER_ZOOM, y as number)).toBeCloseTo(BANNER_FACE_Y);
  });

  test("starts the text inside the art's right edge, by 10 to 20% of it", () => {
    const overlap = 1 - bannerTextStart() / bannerArtWidth();
    expect(overlap).toBeGreaterThanOrEqual(0.1);
    expect(overlap).toBeLessThanOrEqual(0.2);
    expect(BANNER_OVERLAP).toBeCloseTo(overlap, 1);
  });

  test("frames the art of a deck's lower banner the same, only smaller", () => {
    const focus = { x: 0.6, y: 0.5 };
    const scale = DECK_BANNER_HEIGHT / BANNER_HEIGHT;
    const crop = bannerCrop(focus, DECK_BANNER_HEIGHT);
    expect(crop.backgroundPosition).toBe(bannerCrop(focus).backgroundPosition);
    expect(crop.backgroundSize).toBe(`auto ${Math.round(BANNER_ZOOM * DECK_BANNER_HEIGHT)}px`);
    expect(crop.width).toBe(`${bannerArtWidth(DECK_BANNER_HEIGHT)}px`);
    expect(bannerArtWidth(DECK_BANNER_HEIGHT) / bannerArtWidth()).toBeCloseTo(scale, 1);
    expect(bannerTextStart(DECK_BANNER_HEIGHT)).toBeLessThan(bannerArtWidth(DECK_BANNER_HEIGHT));
  });

  test("never draws the art larger than its own pixels", () => {
    // The art is 314 px high: a taller banner art would be blurry.
    expect(BANNER_ZOOM * BANNER_HEIGHT).toBeLessThanOrEqual(314);
  });
});
