import type { MarimoPageCompiler } from "@marimo-team/mdx-marimo/bridge/protocol";
import type { Plugin, ViteDevServer } from "vite";

import { createReadStream, globSync } from "node:fs";
import { fileURLToPath } from "node:url";

const directory = fileURLToPath(
  new URL("dist/", import.meta.resolve("@marimo-lens/python/package.json")),
);
const requirement = /^(#.*)"marimo-lens(?![\w.-])[^"]*"/m;

/**
 * Has the pages of a dev server install the wheel built from this checkout. A
 * site build keeps the requirement each page declares, which PyPI serves.
 */
export function localWheel(compile: MarimoPageCompiler) {
  let server: ViteDevServer | undefined;

  const plugin: Plugin = {
    name: "marimo-lens:local-wheel",
    configureServer(dev) {
      server = dev;
      dev.middlewares.use(`${dev.config.base}${wheel()}`, (_request, response) => {
        // A page on another of the server's addresses installs it too.
        response.setHeader("Access-Control-Allow-Origin", "*");
        response.setHeader("Cache-Control", "no-store");
        createReadStream(`${directory}${wheel()}`).pipe(response);
      });
    },
  };

  const compileForServer: MarimoPageCompiler = async (request) => {
    const page = await compile(request);
    if (server && page.app?.notebookCode) {
      const url = new URL(`${server.config.base}${wheel()}`, origin(server));
      page.app.notebookCode = page.app.notebookCode.replace(
        requirement,
        `$1"marimo-lens @ ${url}"`,
      );
    }
    return page;
  };

  return { compile: compileForServer, plugin };
}

function wheel() {
  const [name] = globSync("*.whl", { cwd: directory });
  if (!name) {
    throw new Error("Build the wheel first with `vp run @marimo-lens/python#wheel`.");
  }
  return name;
}

/** The address a page can fetch from wherever it is open, which Portless knows when it runs the server. */
function origin(server: ViteDevServer) {
  const { PORTLESS_TAILSCALE_URL, PORTLESS_URL } = process.env;
  return PORTLESS_TAILSCALE_URL ?? PORTLESS_URL ?? server.resolvedUrls?.local[0];
}
