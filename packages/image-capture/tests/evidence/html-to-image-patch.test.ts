import { toPng, toSvg } from "html-to-image";
import { cloneNode as cloneNodeEs } from "html-to-image/es/clone-node";
import { toPng as toPngEs } from "html-to-image/es/index";
import { cloneNode } from "html-to-image/lib/clone-node";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { anchorForDetail, relativeOutputBounds } from "../../src/evidence/geometry";
import { captureSelectionSnapshot } from "../../src/evidence/image";
import { assertCapturableIframes, captureElementRaster } from "../../src/evidence/raster";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("html-to-image patch", () => {
  test("copies same-origin iframe body content once", async () => {
    mockOwnerComputedStyle(window);
    const iframe = document.createElement("iframe");
    document.body.append(iframe);
    mockOwnerComputedStyle(iframe.contentWindow!);
    const iframeBody = iframe.contentDocument?.body;
    expect(iframeBody).toBeDefined();
    if (!iframeBody) {
      return;
    }

    const renderedOutput = iframe.contentDocument.createElement("div");
    renderedOutput.dataset.iframeOutput = "";
    renderedOutput.textContent = "Rendered once";
    iframeBody.append(renderedOutput);

    const clone = await cloneNode(iframe, { skipFonts: true }, true);

    expect(clone?.querySelectorAll("[data-iframe-output]")).toHaveLength(1);
  });

  test("rejects an iframe that becomes inaccessible after capture preflight", async () => {
    for (const clone of [cloneNode, cloneNodeEs]) {
      const output = document.createElement("div");
      const iframe = document.createElement("iframe");
      output.append(iframe);
      document.body.append(output);
      const sourceDocument = iframe.contentDocument;
      expect(sourceDocument?.body).toBeDefined();
      assertCapturableIframes(output);
      Object.defineProperty(iframe, "contentDocument", {
        configurable: true,
        get: () => {
          throw new DOMException("Blocked after navigation", "SecurityError");
        },
      });

      await expect(clone(iframe, { skipFonts: true }, true)).rejects.toMatchObject({
        name: "SecurityError",
      });
      output.remove();
    }
  });

  test("resolves iframe resources before adopting the body into the notebook document", async () => {
    installOwnerRasterHarness(window, true);
    const fetchResource = vi.fn<typeof fetch>().mockImplementation(
      async () =>
        new Response(new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" }), {
          status: 200,
        }),
    );
    vi.stubGlobal("fetch", fetchResource);

    const output = document.createElement("div");
    const iframe = document.createElement("iframe");
    output.append(iframe);
    document.body.append(output);
    const iframeWindow = frameRealm(iframe);
    mockOwnerComputedStyle(iframeWindow);

    const iframeDocument = iframe.contentDocument!;
    mockImageLoads(iframeWindow);
    const base = iframeDocument.createElement("base");
    base.href = "https://iframe.example/notebook-assets/";
    iframeDocument.head.append(base);
    const chart = iframeDocument.createElement("div");
    chart.style.backgroundImage = 'url("chart-background.png")';
    iframeDocument.body.append(chart);
    const chartImage = iframeDocument.createElement("img");
    chartImage.setAttribute("src", "chart-image.png");
    iframeDocument.body.append(chartImage);

    const nestedIframe = iframeDocument.createElement("iframe");
    iframeDocument.body.append(nestedIframe);
    mockOwnerComputedStyle(nestedIframe.contentWindow!);
    const nestedDocument = nestedIframe.contentDocument!;
    const nestedBase = nestedDocument.createElement("base");
    nestedBase.href = "https://iframe.example/nested-assets/";
    nestedDocument.head.append(nestedBase);
    const nestedChart = nestedDocument.createElement("div");
    nestedChart.style.backgroundImage = 'url("nested-background.png")';
    nestedDocument.body.append(nestedChart);

    await toPng(output, {
      width: 320,
      height: 180,
      pixelRatio: 1,
      skipFonts: true,
      includeStyleProperties: ["background-image", "display"],
    });

    expect(fetchResource).toHaveBeenCalledWith(
      "https://iframe.example/notebook-assets/chart-background.png",
      undefined,
    );
    expect(fetchResource).toHaveBeenCalledWith(
      "https://iframe.example/notebook-assets/chart-image.png",
      undefined,
    );
    expect(fetchResource).toHaveBeenCalledWith(
      "https://iframe.example/nested-assets/nested-background.png",
      undefined,
    );
  });

  test("renders the live scrolled viewport with its marker at the same local point", async () => {
    vi.stubGlobal("SVGImageElement", SVGElement);
    mockOwnerComputedStyle(window);
    const output = document.createElement("div");
    const renderedOutput = document.createElement("div");
    renderedOutput.dataset.scrolledOutput = "";
    renderedOutput.textContent = "Visible after scrolling";
    output.append(renderedOutput);
    document.body.append(output);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 800 },
      scrollHeight: { configurable: true, value: 600 },
      scrollLeft: { configurable: true, value: 120 },
      scrollTop: { configurable: true, value: 180 },
    });
    output.getBoundingClientRect = () => new DOMRect(0, 0, 400, 240);

    let dataUrl = "";
    const rendered = new Error("rendered");
    await expect(
      captureElementRaster(output, "white", false, undefined, async (node, options) => {
        dataUrl = await toSvg(node, { ...options, skipFonts: true });
        throw rendered;
      }),
    ).rejects.toBe(rendered);
    const svg = new DOMParser().parseFromString(
      decodeURIComponent(dataUrl.slice(dataUrl.indexOf(",") + 1)),
      "image/svg+xml",
    );
    const foreignObject = svg.getElementsByTagName("foreignObject")[0];
    const renderedClone = foreignObject?.firstElementChild;

    expect(svg.documentElement.getAttribute("viewBox")).toBe("0 0 400 240");
    expect(renderedClone?.getAttribute("style")).toContain("width: 800px");
    expect(renderedClone?.getAttribute("style")).toContain("height: 600px");
    expect(renderedClone?.getAttribute("style")).toContain("translate(-120px, -180px)");
    expect(renderedClone?.querySelectorAll("[data-scrolled-output]")).toHaveLength(1);

    const bounds = relativeOutputBounds(output, output);
    expect(bounds).toEqual({ x: 0.15, y: 0.3, width: 0.5, height: 0.4 });
    expect(anchorForDetail({ kind: "point", x: 0.4, y: 0.5 }, bounds)).toEqual({
      kind: "point",
      x: 0.5,
      y: 0.5,
    });
  });

  test("rasterizes a secondary-document root entirely in its owner realm", async () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument!;
    const ownerWindow = frameRealm(frame);
    const harness = installOwnerRasterHarness(ownerWindow, true);
    const ambientCreateElement = vi.spyOn(document, "createElement");
    const ambientCreateElementNS = vi.spyOn(document, "createElementNS");
    const ambientStyle = vi.spyOn(window, "getComputedStyle");
    const ownerStyle = vi.spyOn(ownerWindow, "getComputedStyle");
    const ownerSerialize = vi.spyOn(ownerWindow.XMLSerializer.prototype, "serializeToString");
    const output = ownerDocument.createElement("div");
    output.textContent = "Secondary notebook output";
    ownerDocument.body.append(output);
    output.getBoundingClientRect = () => new ownerWindow.DOMRect(0, 0, 480, 260);

    const dataUrl = await toPngEs(output, {
      width: 480,
      height: 260,
      pixelRatio: 1,
      skipFonts: true,
      includeStyleProperties: ["display", "color", "background-color"],
    });

    expect(dataUrl).toBe("data:image/png;base64,owner-realm");
    expect(harness.context.drawImage).toHaveBeenCalledOnce();
    expect(harness.context.drawImage.mock.calls[0]?.[0]).toBeInstanceOf(harness.ImageClass);
    expect(harness.images[0]).toBeInstanceOf(ownerWindow.EventTarget);
    expect(ownerStyle).toHaveBeenCalled();
    expect(ownerSerialize).toHaveBeenCalled();
    expect(
      ambientCreateElement.mock.calls.some(([tag]) => tag === "canvas" || tag === "style"),
    ).toBe(false);
    expect(ambientCreateElementNS).not.toHaveBeenCalled();
    expect(ambientStyle).not.toHaveBeenCalled();
  });

  test("rasterizes while the owner document is hidden", async () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument!;
    const ownerWindow = frameRealm(frame);
    const decode = vi.fn<HTMLImageElement["decode"]>(() => new Promise<void>(() => {}));
    const harness = installOwnerRasterHarness(ownerWindow, true, decode);
    const requestFrame = vi.fn<typeof requestAnimationFrame>(() => 1);
    Object.defineProperty(ownerDocument, "hidden", {
      configurable: true,
      get: () => true,
    });
    Object.defineProperty(ownerWindow, "requestAnimationFrame", {
      configurable: true,
      value: requestFrame,
    });
    const output = ownerDocument.createElement("div");
    output.textContent = "Backgrounded notebook output";
    ownerDocument.body.append(output);

    const dataUrl = await toPngEs(output, {
      width: 320,
      height: 180,
      pixelRatio: 1,
      skipFonts: true,
      includeStyleProperties: ["display", "color"],
    });

    expect(dataUrl).toBe("data:image/png;base64,owner-realm");
    expect(harness.context.drawImage).toHaveBeenCalledOnce();
    expect(decode).not.toHaveBeenCalled();
    expect(requestFrame).not.toHaveBeenCalled();
  });

  test("rejects an image decode failure", async () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument!;
    const ownerWindow = frameRealm(frame);
    const error = new ownerWindow.DOMException("Raster decode failed", "EncodingError");
    installOwnerRasterHarness(ownerWindow, true, () => Promise.reject(error));
    const output = ownerDocument.createElement("div");
    ownerDocument.body.append(output);

    await expect(
      toPng(output, {
        width: 320,
        height: 180,
        pixelRatio: 1,
        skipFonts: true,
        includeStyleProperties: ["display"],
      }),
    ).rejects.toBe(error);
  });

  test("normalizes cancellation from another realm after real rasterization", async () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const ownerDocument = frame.contentDocument!;
    const ownerWindow = frameRealm(frame);
    const harness = installOwnerRasterHarness(ownerWindow, false);
    const output = ownerDocument.createElement("div");
    ownerDocument.body.append(output);
    output.getBoundingClientRect = () => new ownerWindow.DOMRect(0, 0, 400, 240);
    Object.defineProperties(output, {
      scrollWidth: { configurable: true, value: 400 },
      scrollHeight: { configurable: true, value: 240 },
    });
    const controller = new AbortController();
    const capture = captureSelectionSnapshot({
      selectionId: "selection-secondary",
      marker: { label: "S1", color: "#0880ea" },
      anchor: { kind: "point", x: 0.5, y: 0.5 },
      output,
      signal: controller.signal,
    });

    await vi.waitFor(() => expect(harness.images).toHaveLength(1));
    controller.abort(new DOMException("Closed in the parent realm", "AbortError"));
    harness.images[0]?.finishLoad();

    await expect(capture).rejects.toBeInstanceOf(ownerWindow.DOMException);
    await expect(capture).rejects.toMatchObject({
      name: "AbortError",
      message: "Closed in the parent realm",
    });
  });
});

function installOwnerRasterHarness(
  ownerWindow: OwnerRealm,
  autoLoad: boolean,
  decode: () => Promise<void> = () => Promise.resolve(),
) {
  class OwnerImage extends ownerWindow.EventTarget {
    naturalWidth = 480;
    naturalHeight = 260;
    crossOrigin: string | null = null;
    decoding = "auto";
    onload: ((event: Event) => void) | null = null;
    onerror: ((event: Event) => void) | null = null;
    #src = "";

    decode(): Promise<void> {
      return decode();
    }

    get src(): string {
      return this.#src;
    }

    set src(value: string) {
      this.#src = value;
      images.push(this);
      if (autoLoad) {
        ownerWindow.queueMicrotask(() => this.finishLoad());
      }
    }

    finishLoad(): void {
      const load = ownerWindow.document.createEvent("Event");
      load.initEvent("load", false, false);
      this.onload?.(load);
    }
  }
  const images: Array<OwnerImage> = [];
  const context = {
    fillStyle: "",
    fillRect: vi.fn<CanvasRenderingContext2D["fillRect"]>(),
    drawImage: vi.fn<DrawImage>(),
  };
  Object.defineProperty(ownerWindow, "Image", {
    configurable: true,
    value: OwnerImage,
  });
  Object.defineProperty(ownerWindow, "requestAnimationFrame", {
    configurable: true,
    value: (callback: FrameRequestCallback) => {
      callback(0);
      return 1;
    },
  });
  const canvasOwner: CanvasContextOwner = ownerWindow.HTMLCanvasElement.prototype;
  vi.spyOn(canvasOwner, "getContext").mockReturnValue(context);
  vi.spyOn(ownerWindow.HTMLCanvasElement.prototype, "toDataURL").mockReturnValue(
    "data:image/png;base64,owner-realm",
  );
  mockOwnerComputedStyle(ownerWindow);
  return {
    ImageClass: OwnerImage,
    images,
    context,
  };
}

function mockOwnerComputedStyle(ownerWindow: Window): void {
  const nativeStyle = ownerWindow.getComputedStyle.bind(ownerWindow);
  const pseudoStyle = ownerWindow.document.createElement("div").style;
  pseudoStyle.setProperty("content", "none");
  vi.spyOn(ownerWindow, "getComputedStyle").mockImplementation((element, pseudo) => {
    if (pseudo) {
      return pseudoStyle;
    }
    return nativeStyle(element);
  });
}

function mockImageLoads(ownerWindow: OwnerRealm): void {
  const descriptor = Object.getOwnPropertyDescriptor(ownerWindow.HTMLImageElement.prototype, "src");
  if (!descriptor?.set) {
    throw new Error("Image source setter must be available");
  }
  vi.spyOn(ownerWindow.HTMLImageElement.prototype, "src", "set").mockImplementation(function (
    this: HTMLImageElement,
    value: string,
  ) {
    descriptor.set?.call(this, value);
    ownerWindow.queueMicrotask(() => {
      const load = ownerWindow.document.createEvent("Event");
      load.initEvent("load", false, false);
      this.onload?.(load);
    });
  });
}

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

function frameRealm(frame: HTMLIFrameElement): OwnerRealm {
  const ownerWindow = frame.contentWindow?.self;
  if (!ownerWindow) {
    throw new Error("Iframe window must be available");
  }
  return ownerWindow;
}
