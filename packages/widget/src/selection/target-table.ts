import type { RectAnchor, Selection, SelectionTarget } from "@marimo-lens/protocol";

import { useMemo, useSyncExternalStore } from "react";

import type { NotebookDomAdapter } from "@/notebook/notebook-dom";

import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { containsOpenTree } from "@/notebook/open-tree";

import { resolveFrame } from "./anchor-frame";

/**
 * Where each open selection's target shows: `elements[i]` is the element of
 * `selections[i]`, or null when this view does not show it. A selection on
 * an element that showed text, such as a table row, counts as not shown while
 * its output shows that text nowhere, as after a sort that moves the row to
 * another page. `regions[i]` is where a code target's lines are on its
 * editor now. Content changes resolve targets and layout refreshes code
 * regions. Markers, the dock, and capture share the table.
 */
export type TargetTable = {
  readonly selections: ReadonlyArray<Selection>;
  readonly elements: ReadonlyArray<HTMLElement | null>;
  readonly regions: ReadonlyArray<RectAnchor | null>;
};

/** The element `selectionId` shows on, or null. */
export function targetElement(table: TargetTable, selectionId: string): HTMLElement | null {
  const index = table.selections.findIndex(({ id }) => id === selectionId);
  return index < 0 ? null : (table.elements[index] ?? null);
}

export function useTargetTable(selections: ReadonlyArray<Selection>): TargetTable {
  const dom = useNotebookDom();
  const store = useMemo(() => targetTableStore(dom, selections), [dom, selections]);
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}

function targetTableStore(dom: NotebookDomAdapter, selections: ReadonlyArray<Selection>) {
  let table: TargetTable = { selections, ...resolve(dom, selections, null) };
  const update = (changed: ReadonlyArray<Node> | "code" | null, notify: () => void) => {
    const next = resolve(dom, selections, changed, table);
    // A change that leaves every target on its element and region keeps the
    // table, so readers that only need the elements stay put.
    if (
      next.elements.some((element, index) => element !== table.elements[index]) ||
      next.regions.some((region, index) => !sameRegion(region, table.regions[index] ?? null))
    ) {
      table = { selections, ...next };
      notify();
    }
  };
  return {
    subscribe: (notify: () => void) => {
      if (selections.length === 0) {
        return () => {};
      }
      const stopContent = dom.subscribeContent((changed) => {
        update(changed, notify);
        watchEditors();
      });
      // Typing in an editor changes no target topology, so the editors of
      // code targets report their own changes, and layout reports wrapping.
      const coded = selections.some(({ target }) => target.kind === "code");
      const stopLayout = coded ? dom.subscribeLayout(() => update("code", notify)) : () => {};
      const editors = new dom.window.MutationObserver(() => update("code", notify));
      const watched = new Set<Element>();
      const watchEditors = () => {
        for (const { target } of selections) {
          if (target.kind !== "code") {
            continue;
          }
          const content = dom.codeContent(target.cellIds[0]);
          if (!content || watched.has(content)) {
            continue;
          }
          watched.add(content);
          editors.observe(content, { subtree: true, childList: true, characterData: true });
        }
      };
      watchEditors();
      return () => {
        stopContent();
        stopLayout();
        editors.disconnect();
      };
    },
    getSnapshot: () => table,
  };
}

function sameRegion(left: RectAnchor | null, right: RectAnchor | null): boolean {
  if (left === null || right === null) {
    return left === right;
  }
  return (
    Math.abs(left.x - right.x) < 1e-6 &&
    Math.abs(left.y - right.y) < 1e-6 &&
    Math.abs(left.width - right.width) < 1e-6 &&
    Math.abs(left.height - right.height) < 1e-6
  );
}

/**
 * The element of each selection's target after `changed`. A target on text
 * keeps its element while it stays connected and nothing changed in its
 * output, since finding text reads the whole output. Every other target
 * resolves by ID or selector, which costs a lookup.
 */
function resolve(
  dom: NotebookDomAdapter,
  selections: ReadonlyArray<Selection>,
  changed: ReadonlyArray<Node> | "code" | null,
  previous?: TargetTable,
): Pick<TargetTable, "elements" | "regions"> {
  const targets: ReadonlyArray<SelectionTarget> = selections.map(({ target }) => target);
  const touched = changed === null || changed === "code" ? null : [...new Set(changed)];
  const elements = targets.map((_, index) => previous?.elements[index] ?? null);
  const regions = targets.map((_, index) => previous?.regions[index] ?? null);
  const pending: Array<number> = [];
  for (const [index, target] of targets.entries()) {
    if (changed === "code" && target.kind !== "code") {
      continue;
    }
    const kept = elements[index];
    const unchanged =
      touched !== null &&
      target.kind === "notebook" &&
      target.text !== undefined &&
      kept?.isConnected &&
      !touches(dom.getOutputCell(target.cellIds[0])?.element, touched);
    if (!unchanged) {
      pending.push(index);
    }
  }
  const surfaces = dom.resolveTargets(pending.map((index) => targets[index]));
  for (const [position, index] of pending.entries()) {
    const element = surfaces[position]?.element ?? null;
    const frame = selections[index].anchor.frame;
    const shown = !element || frame?.text === undefined || resolveFrame(element, frame) !== null;
    elements[index] = shown ? element : null;
    regions[index] = surfaces[position]?.region ?? null;
  }
  return { elements, regions };
}

function touches(output: HTMLElement | undefined, changed: ReadonlyArray<Node>): boolean {
  return (
    output === undefined ||
    changed.some((node) => containsOpenTree(output, node) || containsOpenTree(node, output))
  );
}
