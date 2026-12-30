import type { AvailableSnapshot, SelectionAnchor, SelectionSnapshot } from "@marimo-lens/protocol";

export type CapturedSnapshot = {
  metadata: AvailableSnapshot;
  bytes: Uint8Array;
};

export type CaptureResult =
  | { status: "available"; snapshot: CapturedSnapshot }
  | {
      status: "failed";
      snapshot: Extract<SelectionSnapshot, { status: "failed" }>;
    };

/** The label and color a capture draws its mark in, its author's. */
export type Marker = {
  label: string;
  color: string;
};

/** A mark to draw on a cell-output capture, in fractions of the output. */
export type OutputMark = {
  anchor: SelectionAnchor;
  marker: Marker;
};
