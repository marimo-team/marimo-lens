import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";

const files = ["widget.js", "widget.css"];

function change(size: number, recorded: number | undefined, suffix: string) {
  const difference = size - (recorded ?? size);
  const sign = difference > 0 ? "+" : "";
  return difference === 0 ? "" : ` (${sign}${difference.toLocaleString("en-US")}${suffix})`;
}

function report(directory: string, record: string) {
  const lines = existsSync(record) ? readFileSync(record, "utf8").trim().split("\n") : [];
  const main = new Map(
    lines.map((line) => {
      const [name, bytes, gzip] = line.split("\t");
      return [name, { bytes: Number(bytes), gzip: Number(gzip) }];
    }),
  );
  const sizes = files.map((name) => {
    const data = readFileSync(join(directory, name));
    return { name, bytes: data.length, gzip: gzipSync(data, { level: 9 }).length };
  });
  writeFileSync(
    record,
    sizes.map(({ name, bytes, gzip }) => `${name}\t${bytes}\t${gzip}\n`).join(""),
  );
  const text = sizes.map(({ name, bytes, gzip }) => {
    const before = main.get(name);
    return `${name} ${bytes.toLocaleString("en-US")} bytes${change(bytes, before?.bytes, " from main")}, ${gzip.toLocaleString("en-US")} gzipped${change(gzip, before?.gzip, "")}`;
  });
  const changed = sizes.some(({ name, bytes }) => bytes !== (main.get(name)?.bytes ?? bytes));
  return changed
    ? [
        ...text,
        `::notice file=packages/marimo-lens/build.ts,title=Widget size::${text.join("%0A")}`,
      ]
    : text;
}

const [directory, record, ...rest] = process.argv.slice(2);
if (!record || rest.length > 0) {
  throw new Error("Usage: node scripts/widget-size.ts DIRECTORY RECORD");
}
process.stdout.write(`${report(directory, record).join("\n")}\n`);
