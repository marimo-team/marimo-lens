// Checks the built site: each page with live cells installs the wheel in
// packages/marimo-lens/dist from the site's own files.
import { isMarimoPageCellPayload } from "@marimo-team/mdx-marimo/bridge/protocol";
import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import { basename } from "node:path";
import { fileURLToPath } from "node:url";

const site = fileURLToPath(new URL("dist/", import.meta.url));
const packageDirectory = fileURLToPath(
  new URL("../../../packages/marimo-lens/dist/", import.meta.url),
);
const base = process.env.BASE_PATH ?? "";
const wheels = globSync("*.whl", { cwd: packageDirectory });
assert.equal(wheels.length, 1, `Expected one wheel in ${packageDirectory}`);
const [wheel = ""] = wheels;
const bytes = readFileSync(`${packageDirectory}${wheel}`);

let live = 0;
for (const page of globSync("**/*.html", { cwd: site })) {
  const html = readFileSync(`${site}${page}`, "utf8");
  const islands = [...html.matchAll(/data-marimo-payload="([^"]+)"/g)].map(([, payload = ""]) =>
    Buffer.from(payload, "base64url").toString(),
  );
  if (islands.length === 0) {
    continue;
  }
  live += 1;
  const requirements = islands.flatMap((island) => {
    const payload: unknown = JSON.parse(island);
    const code = isMarimoPageCellPayload(payload) ? payload.app?.notebookCode : undefined;
    return code?.match(/(?<=^#.*")marimo-lens(?![\w.-])[^"]*(?=")/gm) ?? [];
  });
  assert.equal(requirements.length, 1, `${page} declares marimo-lens ${requirements.length} times`);
  const [requirement = ""] = requirements;
  const prefix = `marimo-lens @ ${base}/`;
  assert.ok(requirement.startsWith(prefix), `${page} installs "${requirement}"`);
  const path = requirement.slice(prefix.length);
  assert.equal(basename(path), wheel, `${page} installs another version`);
  assert.ok(bytes.equals(readFileSync(`${site}${path}`)), `${page} installs another build`);
}
assert.ok(live > 0, "The site has no page with live cells");
process.stdout.write(`${live} pages install ${wheel} from the site\n`);
