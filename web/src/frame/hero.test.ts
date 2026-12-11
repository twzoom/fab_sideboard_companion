import { expect, test } from "vitest";
import { heroColor, initials } from "./hero";

test.each([
  ["Gravy Bones, Shipwrecked Looter", "GB"],
  ["Ira, Crimson Haze", "IR"],
  ["Kayo", "KA"],
  ["", ""],
])("initials of %s", (hero, expected) => {
  expect(initials(hero)).toBe(expected);
});

test("a hero keeps its color", () => {
  expect(heroColor("Ira")).toBe(heroColor("Ira"));
  expect(heroColor("Ira")).not.toBe(heroColor("Fang"));
});
