import { describe, expect, test } from "vitest";
import {
  ART_RATIO,
  BANNER_FACE_AT,
  BANNER_ZOOM,
  bannerCrop,
  centerPercent,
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

  test("a face in the middle needs no shift of a symmetric layer", () => {
    expect(centerPercent(0.5, 2.4)).toBeCloseTo(50);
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
  test("puts the face right of the text and hands the height to the stylesheet", () => {
    const crop = bannerCrop({ x: 0.6, y: 0.25 });
    expect(crop.backgroundSize).toBe(`${BANNER_ZOOM * 100}% auto`);
    const x = Number.parseFloat(String(crop.backgroundPositionX));
    expect(landing(0.6, BANNER_ZOOM, x)).toBeCloseTo(BANNER_FACE_AT);
    expect((crop as Record<string, unknown>)["--focus-y"]).toBe("0.25");
  });
});
