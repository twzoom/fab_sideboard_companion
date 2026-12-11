// Fails when src/client is not what openapi.json generates (`just web-client` updates both).
import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";

const COMMITTED = join("src", "client");
// Inside web/, so the generator resolves its config and packages.
const FRESH = join("node_modules", ".client-check");

function files(folder) {
  const found = new Map();
  for (const entry of readdirSync(folder, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const path = join(entry.parentPath, entry.name);
    // A Windows checkout may hold CRLF.
    found.set(path.slice(folder.length), readFileSync(path, "utf8").replaceAll("\r\n", "\n"));
  }
  return found;
}

rmSync(FRESH, { recursive: true, force: true });
const bin = join("node_modules", "@hey-api", "openapi-ts", "bin", "run.js");
const done = spawnSync(process.execPath, [bin], {
  env: { ...process.env, CLIENT_OUT: FRESH },
  encoding: "utf8",
});
if (done.status !== 0) {
  console.error(`${done.stdout}${done.stderr}`);
  process.exit(1);
}
const [committed, fresh] = [files(COMMITTED), files(FRESH)];
rmSync(FRESH, { recursive: true, force: true });
const stale = [...new Set([...committed.keys(), ...fresh.keys()])].filter(
  (name) => committed.get(name) !== fresh.get(name),
);
if (stale.length > 0) {
  console.error(`The API client is out of date (run \`just web-client\`): ${stale.join(", ")}`);
  process.exit(1);
}
