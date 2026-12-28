import type { ViewportAnchor } from "./anchor";

export type LabelPlacement = {
  id: string;
  /** The visible part of the marker. */
  viewport: ViewportAnchor;
  label: string;
  agent: boolean;
};

const GAP = 4;
const RECT_LABEL = { top: -18, left: -1, height: 18 };
// A point's label sits 8px above and right of its point, beside a 12px dot.
const POINT_LABEL = { offset: 8, height: 24 };
const POINT_DOT = 12;

/**
 * How far each label shifts right so that labels on the screen do not cover
 * each other or a point's dot. Dots stay on their points. Labels take their
 * place in label order, each shifting just past the labels and dots it would
 * cover.
 */
export function labelShifts(placements: ReadonlyArray<LabelPlacement>): Map<string, number> {
  const taken: Array<DOMRect> = placements.flatMap(({ viewport }) =>
    viewport.kind === "point"
      ? [new DOMRect(viewport.x - POINT_DOT / 2, viewport.y - POINT_DOT / 2, POINT_DOT, POINT_DOT)]
      : [],
  );
  const shifts = new Map<string, number>();
  for (const { id, viewport, label, agent } of placements) {
    const box =
      viewport.kind === "point"
        ? new DOMRect(
            viewport.x + POINT_LABEL.offset,
            viewport.y - POINT_LABEL.offset - POINT_LABEL.height,
            labelWidth(label, agent),
            POINT_LABEL.height,
          )
        : new DOMRect(
            viewport.x + RECT_LABEL.left,
            viewport.y + RECT_LABEL.top,
            labelWidth(label, agent),
            RECT_LABEL.height,
          );
    let shift = 0;
    for (let blocker = covered(box, taken); blocker; blocker = covered(box, taken)) {
      const step = blocker.right + GAP - box.left;
      shift += step;
      box.x += step;
    }
    taken.push(box);
    if (shift > 0) {
      shifts.set(id, shift);
    }
  }
  return shifts;
}

/** The top and bottom of what a marker draws: its label, and its dot or region. */
export function markerExtent(viewport: ViewportAnchor): { top: number; bottom: number } {
  return viewport.kind === "point"
    ? {
        top: viewport.y - POINT_LABEL.offset - POINT_LABEL.height,
        bottom: viewport.y + POINT_DOT / 2,
      }
    : { top: viewport.y + RECT_LABEL.top, bottom: viewport.y + viewport.height };
}

function covered(box: DOMRect, taken: ReadonlyArray<DOMRect>): DOMRect | undefined {
  return taken.find(
    (other) =>
      box.left < other.right + GAP &&
      other.left < box.right + GAP &&
      box.top < other.bottom &&
      other.top < box.bottom,
  );
}

/**
 * The rendered label width: 6 px of padding and 1 px of border on each side,
 * 6 px per character of the 10 px monospace label, and 12 px for an agent's
 * glyph and its gap, at least 30 px.
 */
function labelWidth(label: string, agent: boolean): number {
  return Math.max(30, 14 + label.length * 6 + (agent ? 12 : 0));
}
