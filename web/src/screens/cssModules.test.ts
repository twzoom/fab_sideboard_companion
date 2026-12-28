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

/** A class a CSS module lacks is just `undefined` in the page: no type check notices. */
test("every class read from a CSS module is defined in it", () => {
  const src = join(dirname(fileURLToPath(import.meta.url)), "..");
  const missing: string[] = [];
  const files = readdirSync(src, { recursive: true, encoding: "utf8" });
  for (const file of files.filter((f) => f.endsWith(".tsx"))) {
    const code = readFileSync(join(src, file), "utf8");
    for (const [, name, path = ""] of code.matchAll(/^import (\w+) from "(.+\.module\.css)";/gm)) {
      const css = readFileSync(join(src, dirname(file), path), "utf8");
      for (const [, used] of code.matchAll(new RegExp(`\\b${name}\\.([a-zA-Z_]\\w*)`, "g"))) {
        if (!new RegExp(`\\.${used}(?![\\w-])`).test(css)) missing.push(`${file}: ${used}`);
      }
    }
  }
  expect(missing).toEqual([]);
});
