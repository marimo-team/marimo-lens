import { boundedUtf16, parseErrorCause } from "@marimo-lens/protocol";

import type { CapturedSnapshot, CaptureResult, Marker, OutputMark } from "../types";
import type { SelectionCaptureTarget } from "./capture-plan";
import type { RasterizeElement } from "./raster";

import { composeOutputEvidence, composeSelectionEvidence } from "./evidence-layout";
import { captureOutputEvidence, captureSelectionEvidence } from "./evidence-source";
import { isCaptureAbort, ownerWindow, throwIfCaptureAborted } from "./owner-realm";
import { encodePng } from "./png";

type SelectionCaptureOptions = SelectionCaptureTarget & {
  selectionId: string;
  marker: Marker;
  signal?: AbortSignal;
};

type OutputCaptureOptions = {
  imageId: string;
  output: HTMLElement;
  /** The marks to draw on the output, the analyst's and agents'. */
  marks?: ReadonlyArray<OutputMark>;
  signal?: AbortSignal;
};

export async function captureOutputSnapshot(
  options: OutputCaptureOptions,
): Promise<CapturedSnapshot> {
  return captureOutputSnapshotWith(options);
}

export async function captureSelectionSnapshot(
  options: SelectionCaptureOptions,
): Promise<CaptureResult> {
  return captureSelectionSnapshotWith(options);
}

export function createSnapshotCapture(rasterize: RasterizeElement) {
  return {
    captureOutputSnapshot: (options: OutputCaptureOptions) =>
      captureOutputSnapshotWith(options, rasterize),
    captureSelectionSnapshot: (options: SelectionCaptureOptions) =>
      captureSelectionSnapshotWith(options, rasterize),
  };
}

async function captureOutputSnapshotWith(
  options: OutputCaptureOptions,
  rasterize?: RasterizeElement,
): Promise<CapturedSnapshot> {
  const ownerDocument = options.output.ownerDocument;
  const capturedAt = new (ownerWindow(ownerDocument).Date)().toISOString();
  throwIfCaptureAborted(options.signal, ownerDocument);
  const evidence = await captureOutputEvidence(options.output, options.signal, rasterize);
  throwIfCaptureAborted(options.signal, ownerDocument);
  const canvas = composeOutputEvidence({
    ownerDocument,
    ...evidence,
    marks: options.marks ?? [],
  });
  const encoded = await encodePng(canvas, options.signal);
  throwIfCaptureAborted(options.signal, ownerDocument);
  return {
    metadata: {
      status: "available",
      id: options.imageId,
      mediaType: "image/png",
      width: encoded.width,
      height: encoded.height,
      sha256: encoded.sha256,
      capturedAt,
    },
    bytes: encoded.bytes,
  };
}

async function captureSelectionSnapshotWith(
  options: SelectionCaptureOptions,
  rasterize?: RasterizeElement,
): Promise<CaptureResult> {
  const ownerDocument = options.output.ownerDocument;
  const capturedAt = new (ownerWindow(ownerDocument).Date)().toISOString();
  try {
    throwIfCaptureAborted(options.signal, ownerDocument);
    const evidence = await captureSelectionEvidence(options, options.signal, rasterize);
    throwIfCaptureAborted(options.signal, ownerDocument);
    const canvas = composeSelectionEvidence({
      ownerDocument,
      marker: options.marker,
      ...evidence,
    });
    const encoded = await encodePng(canvas, options.signal);
    throwIfCaptureAborted(options.signal, ownerDocument);
    return {
      status: "available",
      snapshot: {
        metadata: {
          status: "available",
          id: `image:${options.selectionId}`,
          mediaType: "image/png",
          width: encoded.width,
          height: encoded.height,
          sha256: encoded.sha256,
          capturedAt,
        },
        bytes: encoded.bytes,
      },
    };
  } catch (error) {
    if (isCaptureAbort(error)) {
      throw error;
    }
    return {
      status: "failed",
      snapshot: {
        status: "failed",
        capturedAt,
        error: boundedUtf16(errorText(error) ?? "Snapshot capture failed", 240),
      },
    };
  }
}

function errorText(cause: unknown): string | null {
  return parseErrorCause(cause)?.message || null;
}
