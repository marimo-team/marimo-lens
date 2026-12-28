import { spawnSync } from "node:child_process";
import { cpSync, mkdtempDisposableSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { expect, it } from "vite-plus/test";

const scripts = import.meta.dirname;

// Jobs that hold credentials run these commands without installing the workspace.
it.each(["version.ts", "preview.ts"])("%s runs without installed dependencies", (script) => {
  using checkout = mkdtempDisposableSync(join(tmpdir(), "marimo-lens-checkout-"));
  cpSync(scripts, checkout.path, {
    recursive: true,
    filter: (source) => basename(source) !== "node_modules",
  });
  const { status, stderr } = spawnSync(process.execPath, [script, "unexpected"], {
    cwd: checkout.path,
    encoding: "utf8",
  });
  expect(stderr).toContain(`Usage: node scripts/${script}`);
  expect(status).toBe(1);
});
