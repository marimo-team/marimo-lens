import { spawnSync } from "node:child_process";
import { mkdtempDisposableSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vite-plus/test";

const script = join(import.meta.dirname, "widget-size.ts");

it("reports the built widget and announces a change from the recorded size", () => {
  using directory = mkdtempDisposableSync(join(tmpdir(), "marimo-lens-widget-"));
  const record = join(directory.path, "widget-size.tsv");
  const report = (js: number) => {
    writeFileSync(join(directory.path, "widget.js"), "a".repeat(js));
    writeFileSync(join(directory.path, "widget.css"), "b".repeat(200));
    const { stdout, stderr, status } = spawnSync(
      process.execPath,
      [script, directory.path, record],
      { encoding: "utf8" },
    );
    expect({ stderr, status }).toEqual({ stderr: "", status: 0 });
    return stdout;
  };

  const first = report(1000);
  expect(first).toMatch(
    /^widget\.js 1,000 bytes, \d+ gzipped\nwidget\.css 200 bytes, \d+ gzipped\n$/,
  );
  expect(report(1000)).toBe(first);

  const grown = report(51_000);
  expect(grown).toMatch(/^widget\.js 51,000 bytes \(\+50,000 from main\), \d+ gzipped \(\+\d+\)$/m);
  expect(grown).toMatch(/^widget\.css 200 bytes, \d+ gzipped$/m);
  expect(grown).toMatch(
    /^::notice file=packages\/marimo-lens\/build\.ts,title=Widget size::widget\.js 51,000 bytes \(\+50,000 from main\)/m,
  );
  expect(report(50_999)).toContain("widget.js 50,999 bytes (-1 from main)");
});
