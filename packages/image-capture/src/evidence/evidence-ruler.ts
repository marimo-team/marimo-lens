import type { DrawRegion } from "./geometry";

/** The margin left of and above the output that holds the ruler's labels. */
export const RULER_GUTTER = { left: 30, top: 20 };

const INK = "rgb(128, 128, 128)";

/**
 * Draw a ruler in fractions of the output along its top and left edges, with
 * faint lines across it at every tenth, so a reader can name a place on the
 * output as `(x, y)` fractions. Labels sit at every tenth, or every fifth on a
 * side shorter than 360 pixels.
 */
export function drawRuler(context: CanvasRenderingContext2D, region: DrawRegion): void {
  context.save();
  context.font = "10px ui-monospace, SFMono-Regular, Menlo, monospace";
  context.fillStyle = INK;
  context.strokeStyle = INK;
  for (let tenth = 0; tenth <= 10; tenth += 1) {
    const x = region.x + (tenth / 10) * region.width;
    const y = region.y + (tenth / 10) * region.height;
    context.globalAlpha = tenth === 0 || tenth === 10 ? 0.5 : 0.16;
    context.lineWidth = 1;
    line(context, x, region.y, x, region.y + region.height);
    line(context, region.x, y, region.x + region.width, y);
    context.globalAlpha = 0.9;
    line(context, x, region.y - 5, x, region.y);
    line(context, region.x - 5, y, region.x, y);
    if (labelled(tenth, region.width)) {
      context.textAlign = tenth === 0 ? "left" : tenth === 10 ? "right" : "center";
      context.textBaseline = "bottom";
      context.fillText(fraction(tenth), x, region.y - 6);
    }
    if (labelled(tenth, region.height)) {
      context.textAlign = "right";
      context.textBaseline = tenth === 0 ? "top" : tenth === 10 ? "bottom" : "middle";
      context.fillText(fraction(tenth), region.x - 7, y);
    }
  }
  context.restore();
}

function labelled(tenth: number, side: number): boolean {
  return side >= 360 || tenth % 2 === 0;
}

function fraction(tenth: number): string {
  return tenth === 10 ? "1" : tenth === 0 ? "0" : `.${tenth}`;
}

function line(context: CanvasRenderingContext2D, x1: number, y1: number, x2: number, y2: number) {
  context.beginPath();
  context.moveTo(Math.round(x1) + 0.5, Math.round(y1) + 0.5);
  context.lineTo(Math.round(x2) + 0.5, Math.round(y2) + 0.5);
  context.stroke();
}
