import { afterEach, beforeEach, describe, expect, test, vi } from "vite-plus/test";

import type { RasterizeElement } from "../../src/evidence/raster";

import {
  composeOutputEvidence,
  composeSelectionEvidence,
  evidenceLayout,
} from "../../src/evidence/evidence-layout";
import { captureSelectionEvidence } from "../../src/evidence/evidence-source";
import { anchorForDetail, relativeOutputBounds } from "../../src/evidence/geometry";
import { createSnapshotCapture } from "../../src/evidence/image";
import { captureRasterSize } from "../../src/evidence/png";
import {
  assertCapturableIframes,
  resolveCaptureBackground,
  shouldCaptureNode,
} from "../../src/evidence/raster";

const toPng = vi.fn<RasterizeElement>();
const { captureOutputSnapshot, captureSelectionSnapshot } = createSnapshotCapture(toPng);

beforeEach(() => {
  toPng.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

describe("image capture", () => {
  test("rejects a capture context unrelated to the selected element", async () => {
    const output = document.createElement("span");
    const context = document.createElement("article");
    document.body.append(output, context);
    const result = await captureSelectionSnapshot({
      selectionId: "selection-1",
      marker: { label: "S1", color: "#0880ea" },
      output,
      anchor: { kind: "point", x: 0.5, y: 0.5 },
      context,
    });
    expect(result).toMatchObject({
      status: "failed",
      snapshot: { error: expect.stringContaining("ancestor") },
    });
    expect(toPng).not.toHaveBeenCalled();
  });

  test("clips a region to the portion visible in its detail image", () => {
    expect(
      anchorForDetail(
        { kind: "rect", x: 0.125, y: 0.125, width: 0.5, height: 0.5 },
        { x: 0.25, y: 0.25, width: 0.5, height: 0.5 },
      ),
    ).toEqual({ kind: "rect", x: 0, y: 0, width: 0.75, height: 0.75 });
  });

  test("captures one unmarked raster for the full output root", async () => {
    class LoadedImage extends EventTarget {
      naturalWidth = 640;
      naturalHeight = 320;

      set src(_value: string) {
        queueMicrotask(() => this.dispatchEvent(new Event("load")));
      }
    }
    vi.stubGlobal("Image", LoadedImage);
    const context = {
      canvas: Object.assign(document.createElement("canvas"), {
        width: 640,
        height: 320,
      }),
      fillStyle: "",
      fillRect: vi.fn<CanvasRenderingContext2D["fillRect"]>(),
      drawImage: vi.fn<DrawImage>(),
      ...pen(),
    };
    installCanvasContext(window, context);
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((callback) => {
      callback(new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" }));
    });
    toPng.mockResolvedValue("data:image/png;base64,output");
    const output = document.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 200);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 1200 },
      scrollHeight: { configurable: true, value: 600 },
    });

    const result = await captureOutputSnapshot({
      imageId: "image:capture-1",
      output,
    });

    expect(result).toMatchObject({
      metadata: {
        status: "available",
        id: "image:capture-1",
        mediaType: "image/png",
        width: 670,
        height: 340,
        sha256: expect.stringMatching(/^[a-f\d]{64}$/),
      },
      bytes: new Uint8Array([137, 80, 78, 71]),
    });
    expect(toPng).toHaveBeenCalledTimes(1);
    expect(toPng.mock.calls[0]?.[0]).toBe(output);
    expect(toPng.mock.calls[0]?.[1]).toMatchObject({
      width: 1200,
      height: 600,
    });
    expect(context.drawImage).toHaveBeenCalledOnce();
  });

  test("creates decoded images and canvases in the output document", async () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument!;
    const ownerWindow = frameRealm(frame);
    class LoadedImage extends EventTarget {
      naturalWidth = 640;
      naturalHeight = 320;

      set src(_value: string) {
        queueMicrotask(() => this.dispatchEvent(new Event("load")));
      }
    }
    Object.defineProperty(ownerWindow, "Image", { configurable: true, value: LoadedImage });
    const ownerDigest = vi.fn<SubtleCrypto["digest"]>(
      window.crypto.subtle.digest.bind(window.crypto.subtle),
    );
    Object.defineProperty(ownerWindow.crypto, "subtle", {
      configurable: true,
      value: { digest: ownerDigest },
    });
    const context = {
      fillStyle: "",
      fillRect: vi.fn<CanvasRenderingContext2D["fillRect"]>(),
      drawImage: vi.fn<DrawImage>(),
      ...pen(),
    };
    installCanvasContext(ownerWindow, context);
    vi.spyOn(ownerWindow.HTMLCanvasElement.prototype, "toBlob").mockImplementation(
      (callback: BlobCallback) => {
        callback(new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" }));
      },
    );
    const createElement = vi.spyOn(ownerDocument, "createElement");
    toPng.mockResolvedValue("data:image/png;base64,output");
    const output = ownerDocument.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 200);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 200 },
    });

    const result = await captureOutputSnapshot({
      imageId: "image:owned",
      output,
    });

    expect(createElement.mock.calls.some(([name]) => name === "canvas")).toBe(true);
    expect(context.drawImage.mock.calls[0]?.[0]).toBeInstanceOf(LoadedImage);
    expect(result.bytes).toBeInstanceOf(ownerWindow.Uint8Array);
    expect(ownerDigest).toHaveBeenCalledOnce();
  });

  test("bounds transient rasters and final evidence layouts", () => {
    const raster = captureRasterSize(12_000, 8000);
    expect(raster.width).toBeLessThanOrEqual(2048);
    expect(raster.height).toBeLessThanOrEqual(2048);
    expect(raster.width * raster.height).toBeLessThanOrEqual(4_000_000);

    const small = evidenceLayout(640, 480, false);
    expect(small).toEqual({
      width: 640,
      height: 480,
      overview: { x: 0, y: 0, width: 640, height: 480 },
    });
    const large = evidenceLayout(6000, 4000, true);
    expect(large.detail).toBeDefined();
    expect(large.width).toBeLessThanOrEqual(2048);
    expect(large.height).toBeLessThanOrEqual(2048);
    expect(large.width * large.height).toBeLessThanOrEqual(4_000_000);
  });

  test("draws a cell's marks and a fraction ruler on its output", () => {
    const context = markContext(430, 220);
    installCanvasContext(window, context);

    const canvas = composeOutputEvidence({
      ownerDocument: document,
      overview: sourceImage(400, 200),
      detail: null,
      backgroundColor: "#fff",
      marks: [
        {
          anchor: { kind: "rect", x: 0.5, y: 0.5, width: 0.25, height: 0.25 },
          marker: { label: "S2", color: "#1a7a1a" },
        },
      ],
    });

    const [, outputX, outputY, outputWidth, outputHeight] = context.drawImage.mock.calls[0];
    expect([outputWidth, outputHeight]).toEqual([400, 200]);
    expect(canvas.width).toBeGreaterThan(400);
    expect(context.strokeRect).toHaveBeenCalledWith(
      Number(outputX) + 200,
      Number(outputY) + 100,
      100,
      50,
    );
    const texts = context.fillText.mock.calls.map(([text]) => text);
    expect(texts).toEqual(expect.arrayContaining(["0", ".1", ".5", "1", "S2"]));
  });

  test("places the region label outside the selected pixels", () => {
    const context = markContext(400, 200);
    installCanvasContext(window, context);

    composeSelectionEvidence({
      ownerDocument: document,
      overview: sourceImage(400, 200),
      detail: null,
      backgroundColor: "#fff",
      anchor: { kind: "rect", x: 0.04, y: 0.12, width: 0.5, height: 0.4 },
      marker: { label: "S1", color: "#0880ea" },
    });

    const [selectionX, selectionY] = context.strokeRect.mock.calls[0];
    const [labelX, labelY, , labelHeight] = context.roundRect.mock.calls[0];
    expect(labelX).toBe(selectionX);
    expect(labelY + labelHeight).toBeLessThanOrEqual(selectionY);
  });

  test.each([
    { color: "#ffff00", text: "#0f172a" },
    { color: "#7c3aed", text: "#f8fafc" },
  ])("draws a $color mark with label text that reads on it", ({ color, text }) => {
    const context = markContext(400, 200);
    const drawn: Array<{ stroke: string; text: string }> = [];
    context.fillText.mockImplementation(() => {
      drawn.push({ stroke: String(context.strokeStyle), text: String(context.fillStyle) });
    });
    installCanvasContext(window, context);

    composeSelectionEvidence({
      ownerDocument: document,
      overview: sourceImage(400, 200),
      detail: null,
      backgroundColor: "#fff",
      anchor: { kind: "rect", x: 0.04, y: 0.12, width: 0.5, height: 0.4 },
      marker: { label: "S2", color },
    });

    expect(drawn).toEqual([{ stroke: color, text }]);
  });

  test("derives detail marker bounds from the element actually captured", () => {
    const output = document.createElement("div");
    const detail = document.createElement("div");
    output.append(detail);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 200 },
      scrollLeft: { configurable: true, value: 20 },
      scrollTop: { configurable: true, value: 10 },
    });
    output.getBoundingClientRect = () => new DOMRect(100, 50, 300, 160);
    detail.getBoundingClientRect = () => new DOMRect(180, 90, 100, 50);

    expect(relativeOutputBounds(detail, output)).toEqual({
      x: 0.25,
      y: 0.25,
      width: 0.25,
      height: 0.25,
    });
  });

  test("derives marker bounds in layout pixels when the output is scaled", () => {
    const output = document.createElement("div");
    const detail = document.createElement("div");
    output.append(detail);
    Object.defineProperties(output, {
      offsetWidth: { configurable: true, value: 300 },
      offsetHeight: { configurable: true, value: 160 },
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 200 },
      scrollLeft: { configurable: true, value: 20 },
      scrollTop: { configurable: true, value: 10 },
    });
    output.getBoundingClientRect = () => new DOMRect(100, 50, 240, 128);
    detail.getBoundingClientRect = () => new DOMRect(180, 82, 80, 40);

    expect(relativeOutputBounds(detail, output)).toEqual({
      x: 0.3,
      y: 0.25,
      width: 0.25,
      height: 0.25,
    });
  });

  test("captures detail first and keeps the pre-capture target bounds", async () => {
    class LoadedImage extends EventTarget {
      naturalWidth = 640;
      naturalHeight = 480;

      set src(_value: string) {
        queueMicrotask(() => this.dispatchEvent(new Event("load")));
      }
    }
    vi.stubGlobal("Image", LoadedImage);
    const output = document.createElement("div");
    const detail = document.createElement("div");
    const scroller = document.createElement("div");
    const leaf = document.createElement("span");
    detail.append(leaf);
    scroller.append(detail);
    output.append(scroller);
    Object.defineProperties(scroller, {
      scrollHeight: { configurable: true, value: 600 },
      clientHeight: { configurable: true, value: 100 },
      scrollTop: { configurable: true, value: 200 },
    });
    leaf.getBoundingClientRect = () => new DOMRect(160, 85, 20, 16);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 3000 },
      scrollHeight: { configurable: true, value: 1500 },
    });
    output.getBoundingClientRect = () => new DOMRect(0, 0, 600, 400);
    detail.getBoundingClientRect = () => new DOMRect(100, 75, 220, 44);
    let resolveDetail!: (value: string) => void;
    const detailCapture = new Promise<string>((resolve) => {
      resolveDetail = resolve;
    });
    toPng
      .mockImplementationOnce(() => detailCapture)
      .mockResolvedValueOnce("data:image/png;base64,overview");

    const capture = captureSelectionEvidence(
      {
        anchor: { kind: "point", x: 0.06, y: 0.06 },
        output,
        detailElement: leaf,
      },
      undefined,
      toPng,
    );

    expect(toPng.mock.calls[0]?.[0]).toBe(detail);
    detail.getBoundingClientRect = () => new DOMRect(900, 600, 600, 300);
    resolveDetail("data:image/png;base64,detail");
    const sources = await capture;

    expect(toPng.mock.calls.map(([element]) => element)).toEqual([detail, output]);
    expect(sources.detail?.bounds).toEqual({
      x: 1 / 30,
      y: 0.05,
      width: 220 / 3000,
      height: 44 / 1500,
    });
  });

  test("captures a large output root as visible detail before its full overview", async () => {
    class LoadedImage extends EventTarget {
      naturalWidth = 640;
      naturalHeight = 480;

      set src(_value: string) {
        queueMicrotask(() => this.dispatchEvent(new Event("load")));
      }
    }
    vi.stubGlobal("Image", LoadedImage);
    const output = document.createElement("div");
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 3000 },
      scrollHeight: { configurable: true, value: 1500 },
      scrollLeft: { configurable: true, value: 300 },
      scrollTop: { configurable: true, value: 150 },
    });
    output.getBoundingClientRect = () => new DOMRect(0, 0, 600, 400);
    toPng
      .mockResolvedValueOnce("data:image/png;base64,detail")
      .mockResolvedValueOnce("data:image/png;base64,overview");

    const sources = await captureSelectionEvidence(
      {
        anchor: { kind: "point", x: 0.2, y: 0.2 },
        output,
        detailElement: output,
      },
      undefined,
      toPng,
    );

    expect(toPng.mock.calls).toHaveLength(2);
    expect(toPng.mock.calls[0]?.[1]).toMatchObject({ width: 600, height: 400 });
    expect(toPng.mock.calls[1]?.[1]).toMatchObject({ width: 3000, height: 1500 });
    expect(sources.detail?.bounds).toEqual({
      x: 0.1,
      y: 0.1,
      width: 0.2,
      height: 400 / 1500,
    });
  });

  test("fails explicitly for inaccessible iframes nested in an open shadow root", () => {
    const output = document.createElement("div");
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });
    const iframe = document.createElement("iframe");
    Object.defineProperty(iframe, "contentDocument", { configurable: true, value: null });
    shadow.append(iframe);
    output.append(host);

    expect(() => assertCapturableIframes(output)).toThrow(/iframe content/i);
  });

  test("fails explicitly for an inaccessible iframe inside an accessible iframe", () => {
    const output = document.createElement("div");
    const outer = document.createElement("iframe");
    output.append(outer);
    document.body.append(output);
    const inner = outer.contentDocument!.createElement("iframe");
    Object.defineProperty(inner, "contentDocument", { configurable: true, value: null });
    outer.contentDocument!.body.append(inner);

    expect(() => assertCapturableIframes(output)).toThrow(/iframe content/i);
  });

  test("rejects capture when an iframe becomes inaccessible during rasterization", async () => {
    const output = document.createElement("div");
    const iframe = document.createElement("iframe");
    output.append(iframe);
    document.body.append(output);
    expect(iframe.contentDocument?.body).toBeDefined();
    toPng.mockImplementation(async () => {
      Object.defineProperty(iframe, "contentDocument", {
        configurable: true,
        value: null,
      });
      return "data:image/png;base64,incomplete";
    });

    await expect(
      captureOutputSnapshot({
        imageId: "image:iframe-navigation",
        output,
      }),
    ).rejects.toThrow(/iframe content/i);
  });

  test("resolves a transparent shadow output against its host background", () => {
    const host = document.createElement("div");
    host.style.backgroundColor = "rgb(12, 34, 56)";
    const shadow = host.attachShadow({ mode: "open" });
    const output = document.createElement("div");
    shadow.append(output);
    document.body.append(host);

    expect(resolveCaptureBackground(output)).toBe("rgb(12, 34, 56)");
  });

  test("leaves out images with no source, which draw nothing", () => {
    const empty = document.createElement("img");
    const drawn = document.createElement("img");
    drawn.src = "data:image/png;base64,iVBORw0KGgo=";

    expect(shouldCaptureNode(empty)).toBe(false);
    expect(shouldCaptureNode(drawn)).toBe(true);
  });

  test("filters Lens UI and reports renderer failures as failed snapshots", async () => {
    const lensUi = document.createElement("div");
    lensUi.setAttribute("data-marimo-lens-ui", "");
    const child = document.createElement("button");
    lensUi.append(child);
    expect(shouldCaptureNode(child)).toBe(false);

    const output = document.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 8000, 5000);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 8000 },
      scrollHeight: { configurable: true, value: 5000 },
    });
    toPng.mockRejectedValueOnce(new Error(`${"e".repeat(239)}😀`));
    const result = await captureSelectionSnapshot({
      selectionId: "selection-1",
      marker: { label: "S1", color: "#0880ea" },
      anchor: { kind: "point", x: 0.5, y: 0.5 },
      output,
    });

    expect(result).toMatchObject({ status: "failed", snapshot: { error: "e".repeat(239) } });
    expect(toPng.mock.calls[0]?.[1]).toMatchObject({
      canvasWidth: expect.any(Number),
      canvasHeight: expect.any(Number),
      pixelRatio: 1,
    });
  });

  test("names media from another origin when the browser withholds its pixels", async () => {
    const output = document.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 240);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 240 },
    });
    toPng.mockRejectedValueOnce(
      new DOMException(
        "Failed to execute 'toDataURL' on 'HTMLCanvasElement': Tainted canvases may not be exported.",
        "SecurityError",
      ),
    );
    const result = await captureSelectionSnapshot({
      selectionId: "selection-1",
      marker: { label: "S1", color: "#0880ea" },
      anchor: { kind: "point", x: 0.5, y: 0.5 },
      output,
    });

    expect(result).toMatchObject({
      status: "failed",
      snapshot: { error: "Output contains media from another origin that cannot be captured" },
    });
  });

  test("names an iframe that becomes inaccessible during capture", async () => {
    const output = document.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 240);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 240 },
    });
    const loaded = document.createElement("iframe");
    document.body.append(loaded);
    const frameDocument = loaded.contentDocument;
    const frame = document.createElement("iframe");
    let reads = 0;
    // The first read is the check before capture, and later reads see the
    // frame after it navigated to another origin.
    Object.defineProperty(frame, "contentDocument", {
      get: () => {
        reads += 1;
        if (reads > 1) {
          throw new DOMException("Blocked a frame", "SecurityError");
        }
        return frameDocument;
      },
    });
    output.append(frame);
    toPng.mockRejectedValueOnce(new DOMException("Blocked a frame", "SecurityError"));
    const result = await captureSelectionSnapshot({
      selectionId: "selection-1",
      marker: { label: "S1", color: "#0880ea" },
      anchor: { kind: "point", x: 0.5, y: 0.5 },
      output,
    });

    expect(result).toMatchObject({
      status: "failed",
      snapshot: { error: "Output contains iframe content that cannot be captured" },
    });
  });

  test("aborts an in-flight renderer capture", async () => {
    const output = document.createElement("div");
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 240);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 240 },
    });
    let resolveCapture!: (dataUrl: string) => void;
    toPng.mockReturnValue(
      new Promise((resolve) => {
        resolveCapture = resolve;
      }),
    );
    const controller = new AbortController();
    const capture = captureSelectionSnapshot({
      selectionId: "selection-1",
      marker: { label: "S1", color: "#0880ea" },
      anchor: { kind: "point", x: 0.5, y: 0.5 },
      output,
      signal: controller.signal,
    });

    controller.abort(new DOMException("Lens closed", "AbortError"));
    resolveCapture("data:image/png;base64,overview");

    await expect(capture).rejects.toMatchObject({ name: "AbortError" });
  });

  test("propagates an ambient cancellation from a secondary document capture", async () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument;
    const ownerWindow = frame.contentWindow?.self;
    if (!ownerDocument || !ownerWindow) {
      throw new Error("Iframe realm must be available");
    }
    const output = ownerDocument.createElement("div");
    output.getBoundingClientRect = () => new ownerWindow.DOMRect(0, 0, 400, 240);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 240 },
    });
    ownerDocument.body.append(output);
    const cancellation = new DOMException("Parent renderer canceled", "AbortError");
    toPng.mockRejectedValueOnce(cancellation);

    await expect(
      captureSelectionSnapshot({
        selectionId: "selection-1",
        marker: { label: "S1", color: "#0880ea" },
        anchor: { kind: "point", x: 0.5, y: 0.5 },
        output,
      }),
    ).rejects.toBe(cancellation);
  });
});

type OwnerRealm = Window & typeof globalThis;

interface RasterCanvasContext {
  fillStyle: CanvasRenderingContext2D["fillStyle"];
  fillRect: CanvasRenderingContext2D["fillRect"];
  drawImage: DrawImage;
}

type DrawImage = (
  image: CanvasImageSource,
  sourceX: number,
  sourceY: number,
  sourceWidth: number,
  sourceHeight: number,
  destinationX: number,
  destinationY: number,
  destinationWidth: number,
  destinationHeight: number,
) => void;

interface CanvasContextOwner {
  getContext(contextId: "2d"): RasterCanvasContext | null;
}

function installCanvasContext(ownerWindow: OwnerRealm, context: RasterCanvasContext): void {
  const canvasOwner: CanvasContextOwner = ownerWindow.HTMLCanvasElement.prototype;
  vi.spyOn(canvasOwner, "getContext").mockReturnValue(context);
}

function frameRealm(frame: HTMLIFrameElement): OwnerRealm {
  const ownerWindow = frame.contentWindow?.self;
  if (!ownerWindow) {
    throw new Error("Iframe window must be available");
  }
  return ownerWindow;
}

function sourceImage(naturalWidth: number, naturalHeight: number): HTMLImageElement {
  const image = document.createElement("img");
  Object.defineProperties(image, {
    naturalWidth: { configurable: true, value: naturalWidth },
    naturalHeight: { configurable: true, value: naturalHeight },
  });
  return image;
}

/** A recording 2D context with the calls a mark and its label make. */
function markContext(width: number, height: number) {
  return {
    canvas: Object.assign(document.createElement("canvas"), { width, height }),
    fillStyle: "",
    shadowColor: "",
    shadowBlur: 0,
    fillRect: vi.fn<CanvasRenderingContext2D["fillRect"]>(),
    drawImage: vi.fn<DrawImage>(),
    strokeRect: vi.fn<CanvasRenderingContext2D["strokeRect"]>(),
    measureText: vi.fn<(text: string) => Pick<TextMetrics, "width">>(() => ({ width: 17 })),
    roundRect: vi.fn<CanvasRenderingContext2D["roundRect"]>(),
    fill: vi.fn<CanvasRenderingContext2D["fill"]>(),
    ...pen(),
  };
}

/** The canvas calls a ruler and a mark make, recorded. */
function pen() {
  return {
    strokeStyle: "",
    globalAlpha: 1,
    lineWidth: 0,
    font: "",
    textAlign: "",
    textBaseline: "",
    save: vi.fn<CanvasRenderingContext2D["save"]>(),
    restore: vi.fn<CanvasRenderingContext2D["restore"]>(),
    beginPath: vi.fn<CanvasRenderingContext2D["beginPath"]>(),
    moveTo: vi.fn<CanvasRenderingContext2D["moveTo"]>(),
    lineTo: vi.fn<CanvasRenderingContext2D["lineTo"]>(),
    stroke: vi.fn<CanvasRenderingContext2D["stroke"]>(),
    fillText: vi.fn<CanvasRenderingContext2D["fillText"]>(),
  };
}
