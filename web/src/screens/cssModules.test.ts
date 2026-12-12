import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";

/**
 * A class defined twice in one CSS module merges into one rule: the second silently overrides
 * the first (a layout class once turned a scrolling grid into a wrapping flex row). Classes
 * grouped with others (`.a, .b {`) and selectors with a context or a state (`.a .b`,
 * `.a:hover`) are not counted.
 */
test("no top-level class is defined twice in a CSS module", () => {
  const dir = dirname(fileURLToPath(import.meta.url));
  const twice: string[] = [];
  for (const file of readdirSync(dir).filter((f) => f.endsWith(".module.css"))) {
    const css = readFileSync(join(dir, file), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const seen = new Set<string>();
    for (const match of css.matchAll(/(?<![,\w]\s*)^\.([\w-]+)\s*\{/gm)) {
      const name = match[1] ?? "";
      if (seen.has(name)) twice.push(`${file}: .${name}`);
      seen.add(name);
    }
  }
  expect(twice).toEqual([]);
});
