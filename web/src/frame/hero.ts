/** The hero's initials: "Gravy Bones, Shipwrecked Looter" is GB, "Ira, Crimson Haze" is IR. */
export function initials(hero: string): string {
  const [first = "", second] = (hero.split(",")[0] ?? "").trim().split(/\s+/);
  return (second === undefined ? first.slice(0, 2) : `${first[0]}${second[0]}`).toUpperCase();
}

/** A dark color of the hero's own, the same on every page. */
export function heroColor(hero: string): string {
  let hash = 0;
  for (const char of hero) hash = (hash * 31 + (char.codePointAt(0) ?? 0)) % 360;
  return `hsl(${hash} 45% 22%)`;
}
