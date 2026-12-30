import type { MarimoPageCompiler } from "@marimo-team/mdx-marimo/bridge/protocol";
import type { Plugin } from "vite";

import { createHash } from "node:crypto";
import { globSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const directory = fileURLToPath(
  new URL("dist/", import.meta.resolve("@marimo-lens/python/package.json")),
);
const requirement = /^(#.*)"marimo-lens(?![\w.-])[^"]*"/m;

/**
 * Publishes the wheel built from this checkout with the site and points the
 * `marimo-lens` requirement of each compiled page at its path. The island
 * element in the theme puts the page's origin in front of that path.
 */
export function siteWheel(compile: MarimoPageCompiler) {
  let wheel: ReturnType<typeof readWheel>;
  let base: string;

  const plugin: Plugin = {
    name: "marimo-lens:site-wheel",
    configResolved(config) {
      wheel = readWheel();
      base = config.base;
    },
    configureServer(server) {
      server.middlewares.use(`${base}${wheel.path}`, (_request, response) => {
        // Pages keep this path when the wheel is rebuilt while the server runs.
        response.setHeader("Cache-Control", "no-store");
        response.end(readFileSync(wheel.file));
      });
    },
    generateBundle() {
      this.emitFile({ type: "asset", fileName: wheel.path, source: wheel.bytes });
    },
  };

  const compileWithWheel: MarimoPageCompiler = async (request) => {
    const page = await compile(request);
    const code = page.app?.notebookCode;
    if (!page.app || !code) {
      return page;
    }
    const notebookCode = code.replace(requirement, `$1"marimo-lens @ ${base}${wheel.path}"`);
    if (notebookCode === code && /marimo[-_.]lens/i.test(code)) {
      throw new Error(
        `${request.filename} uses marimo-lens in a live cell. List "marimo-lens" in double quotes under dependencies in its marimo-config block.`,
      );
    }
    return { ...page, app: { ...page.app, notebookCode } };
  };

  return { compile: compileWithWheel, plugin };
}

function readWheel() {
  const names = globSync("*.whl", { cwd: directory });
  const [name] = names;
  if (!name || names.length > 1) {
    throw new Error(
      `Expected one wheel in ${directory}, found ${names.join(", ") || "none"}. Remove that folder and run \`vp run @marimo-lens/python#wheel\`.`,
    );
  }
  const file = `${directory}${name}`;
  const bytes = readFileSync(file);
  // Wheels of one version share a file name, and browsers cache them by URL.
  const digest = createHash("sha256").update(bytes).digest("hex").slice(0, 16);
  return { bytes, file, path: `wheels/${digest}/${name}` };
}
