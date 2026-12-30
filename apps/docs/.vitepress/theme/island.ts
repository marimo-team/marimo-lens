import type { MarimoIslandElement } from "@marimo-team/mdx-marimo/bridge/element";

import { isMarimoPageCellPayload } from "@marimo-team/mdx-marimo/bridge/protocol";
import {
  defaultMarimoElementName,
  defineMarimoIslandElement,
} from "@marimo-team/mdx-marimo/element";

type IslandConstructor = new () => MarimoIslandElement & { connectedCallback(): void };

// Server rendering has no custom elements and gets undefined here.
// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The package types its element as a plain HTMLElement.
const Island = defineMarimoIslandElement(`${defaultMarimoElementName}-base`) as
  | IslandConstructor
  | undefined;

if (Island) {
  customElements.define(
    defaultMarimoElementName,
    class extends Island {
      override connectedCallback() {
        this.payload ??= readApp(this.dataset.marimoPayload ?? "");
        super.connectedCallback();
      }
    },
  );
}

/**
 * Reads the payload that carries a page's notebook. Pyodide runs in a worker
 * without a base URL, so the wheel's path gets the origin the page is open at.
 */
function readApp(encoded: string) {
  const binary = atob(encoded.replaceAll("-", "+").replaceAll("_", "/"));
  const bytes = Uint8Array.from(binary, (character) => character.charCodeAt(0));
  const payload: unknown = JSON.parse(new TextDecoder().decode(bytes));
  if (!isMarimoPageCellPayload(payload) || !payload.app?.notebookCode) {
    // The element reads the page's other cells from their attributes.
    return undefined;
  }
  payload.app.notebookCode = payload.app.notebookCode.replace(
    '"marimo-lens @ /',
    `"marimo-lens @ ${location.origin}/`,
  );
  return payload;
}
