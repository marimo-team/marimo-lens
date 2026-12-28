import type { captureOutputSnapshot } from "@marimo-lens/image-capture";
import type { DomHintBounds, Selection, SelectionAnchor } from "@marimo-lens/protocol";
import type { RefObject } from "react";

import { relativeOutputBounds } from "@marimo-lens/image-capture";
import { useEffect } from "react";

import type { LensProtocol } from "@/anywidget/lens-protocol";
import type { NotebookDomAdapter } from "@/notebook/notebook-dom";

import { LensProtocolError } from "@/anywidget/client";
import { documentTargetFields } from "@/notebook/document-identity";
import { containsOpenTree } from "@/notebook/open-tree";
import { markHex } from "@/selection/mark-color";

/**
 * Answer the kernel's cell-output captures addressed to this view with the
 * output as the analyst sees it, with the open marks on it or on elements in
 * it in their authors' colors. The view announces the document and keys that
 * selections made in it carry, so the kernel can choose it for
 * `cell_image(view=...)`.
 */
export function useOutputCapture(
  protocol: LensProtocol,
  dom: NotebookDomAdapter,
  capture: typeof captureOutputSnapshot,
  stateRef: RefObject<{ selections: ReadonlyArray<Selection> }>,
): void {
  useEffect(
    () =>
      protocol.onOutputCapture(
        () => documentTargetFields(dom.document),
        async (command, signal) => {
          await dom.afterNextPaint(signal);
          const output = dom.getOutputCell(command.payload.outputCellId);
          if (!output) {
            throw new LensProtocolError(
              "output_unavailable",
              `Output ${command.payload.outputCellId} is unavailable`,
            );
          }
          const element = output.element;
          const marks = stateRef.current.selections.flatMap(({ target, anchor, label, author }) => {
            const marked = dom.getTarget(target)?.element;
            if (!marked || (marked !== element && !containsOpenTree(element, marked))) {
              return [];
            }
            const marker = { label, color: markHex(author.color) };
            return [{ anchor: inOutput(anchor, relativeOutputBounds(marked, element)), marker }];
          });
          const result = await capture({
            imageId: `image:${command.requestId}`,
            output: element,
            marks,
            signal,
          });
          const current = dom.getOutputCell(command.payload.outputCellId);
          if (!element.isConnected || current?.element !== element) {
            throw new LensProtocolError(
              "capture_failed",
              "The output changed before capture completed",
            );
          }
          return {
            image: result.metadata,
            bytes: result.bytes,
          };
        },
      ),
    [capture, dom, protocol, stateRef],
  );
}

/** An anchor on an element of an output, restated in fractions of the output. */
function inOutput(anchor: SelectionAnchor, bounds: DomHintBounds): SelectionAnchor {
  const x = bounds.x + anchor.x * bounds.width;
  const y = bounds.y + anchor.y * bounds.height;
  if (anchor.kind === "point") {
    return { kind: "point", x, y };
  }
  return {
    kind: "rect",
    x,
    y,
    width: anchor.width * bounds.width,
    height: anchor.height * bounds.height,
  };
}
