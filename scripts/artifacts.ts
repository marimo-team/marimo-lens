import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

export function artifacts(version: string) {
  return {
    wheel: `marimo_lens-${version}-py3-none-any.whl`,
    sdist: `marimo_lens-${version}.tar.gz`,
    manifest: `marimo-lens-${version}-SHA256SUMS`,
  };
}

export function checksums(directory: string, version: string) {
  const { wheel, sdist } = artifacts(version);
  return [wheel, sdist]
    .map((name) => {
      const bytes = readFileSync(join(directory, name));
      return `${createHash("sha256").update(bytes).digest("hex")}  ${name}\n`;
    })
    .join("");
}
