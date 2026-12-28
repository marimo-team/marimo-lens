import type { SelectionAnchor } from "@marimo-lens/protocol";

import { textOn } from "@marimo-lens/protocol";

import type { Marker } from "../types";
import type { DrawRegion } from "./geometry";

import { clamp } from "./geometry";

const MARKER_LABEL_EDGE_GAP = 2;

export function drawMarker(
  context: CanvasRenderingContext2D,
  anchor: SelectionAnchor,
  marker: Marker,
  region: DrawRegion,
): void {
  const x = region.x + anchor.x * region.width;
  const y = region.y + anchor.y * region.height;
  context.save();
  context.strokeStyle = marker.color;
  context.fillStyle = marker.color;
  context.lineWidth = 4;
  context.shadowColor = "rgba(0, 0, 0, 0.38)";
  context.shadowBlur = 4;
  if (anchor.kind === "point") {
    context.beginPath();
    context.arc(x, y, 7, 0, Math.PI * 2);
    context.fill();
    // The ring casts no shadow, so the dot keeps its color to its edge.
    context.shadowColor = "transparent";
    context.strokeStyle = "white";
    context.lineWidth = 3;
    context.stroke();
  } else {
    context.strokeRect(x, y, anchor.width * region.width, anchor.height * region.height);
  }
  context.shadowColor = "transparent";
  drawLabel(
    context,
    marker,
    x,
    y,
    anchor.kind === "rect"
      ? {
          x,
          y,
          width: anchor.width * region.width,
          height: anchor.height * region.height,
        }
      : null,
  );
  context.restore();
}

function drawLabel(
  context: CanvasRenderingContext2D,
  { label, color }: Marker,
  x: number,
  y: number,
  selection: DrawRegion | null,
): void {
  context.font = "600 14px ui-sans-serif, system-ui, sans-serif";
  const width = Math.ceil(context.measureText(label).width) + 14;
  const height = 24;
  const position = labelPosition(context.canvas, width, height, x, y, selection);
  // The label reads over any output, so it keeps most of the mark's color.
  context.globalAlpha = 0.82;
  context.fillStyle = color;
  context.beginPath();
  context.roundRect(position.x, position.y, width, height, 6);
  context.fill();
  context.globalAlpha = 1;
  // The label reads as the dock's filled label does, on the darkened fill.
  context.fillStyle = textOn(color, 0.14);
  context.textBaseline = "middle";
  context.fillText(label, position.x + 7, position.y + height / 2);
}

function labelPosition(
  canvas: HTMLCanvasElement,
  width: number,
  height: number,
  x: number,
  y: number,
  selection: DrawRegion | null,
) {
  const inset = selection ? 0 : 2;
  const maxX = Math.max(inset, canvas.width - width - inset);
  const maxY = Math.max(inset, canvas.height - height - inset);
  const alignedX = clamp(selection?.x ?? x + 10, inset, maxX);
  const above = selection ? selection.y - height : y - height - 10;
  if (above >= inset) {
    return { x: alignedX, y: above };
  }

  if (selection) {
    const left = selection.x - width - MARKER_LABEL_EDGE_GAP;
    if (left >= inset) {
      return { x: left, y: clamp(selection.y, inset, maxY) };
    }
    const right = selection.x + selection.width + MARKER_LABEL_EDGE_GAP;
    if (right + width <= canvas.width - inset) {
      return { x: right, y: clamp(selection.y, inset, maxY) };
    }
    const below = selection.y + selection.height + MARKER_LABEL_EDGE_GAP;
    if (below + height <= canvas.height - inset) {
      return { x: alignedX, y: below };
    }
  }

  return { x: alignedX, y: clamp(y + 10, inset, maxY) };
}
