import { parseErrorCause } from "@marimo-lens/protocol";
import { toPng } from "html-to-image";

import { outputContentMetrics, parentElementAcrossShadow } from "./geometry";
import { ownerError, ownerWindow, throwIfCaptureAborted } from "./owner-realm";
import { captureRasterSize } from "./png";

const TRANSPARENT_PIXEL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVQI12NgAAIABQABNjN9GQAAAAlwSFlzAAAWJQAAFiUBSVIk8AAAAA0lEQVI12P4z8BQDwAEgAF/QualIQAAAABJRU5ErkJggg==";
const HIDE_SCROLLBARS = `
  * { scrollbar-width: none; -ms-overflow-style: none; }
  *::-webkit-scrollbar { display: none; }
`;
const CAPTURE_STYLE_PROPERTIES = [
  "width",
  "height",
  "min-width",
  "min-height",
  "max-width",
  "max-height",
  "box-sizing",
  "aspect-ratio",
  "display",
  "position",
  "top",
  "left",
  "bottom",
  "right",
  "z-index",
  "float",
  "clear",
  "flex",
  "flex-direction",
  "flex-wrap",
  "flex-grow",
  "flex-shrink",
  "flex-basis",
  "align-items",
  "align-self",
  "align-content",
  "justify-content",
  "justify-items",
  "justify-self",
  "gap",
  "order",
  "grid-template-columns",
  "grid-template-rows",
  "grid-template-areas",
  "grid-auto-flow",
  "grid-auto-columns",
  "grid-auto-rows",
  "grid-column",
  "grid-row",
  "row-gap",
  "column-gap",
  "margin",
  "margin-top",
  "margin-right",
  "margin-bottom",
  "margin-left",
  "padding",
  "padding-top",
  "padding-right",
  "padding-bottom",
  "padding-left",
  "font",
  "font-family",
  "font-size",
  "font-weight",
  "font-style",
  "line-height",
  "letter-spacing",
  "word-spacing",
  "text-align",
  "text-decoration",
  "text-transform",
  "text-indent",
  "text-shadow",
  "white-space",
  "text-wrap",
  "word-break",
  "text-overflow",
  "vertical-align",
  "color",
  "background",
  "background-color",
  "background-image",
  "background-size",
  "background-position",
  "background-repeat",
  "background-clip",
  "border",
  "border-width",
  "border-style",
  "border-color",
  "border-top",
  "border-right",
  "border-bottom",
  "border-left",
  "border-radius",
  "outline",
  "box-shadow",
  "opacity",
  "filter",
  "backdrop-filter",
  "mix-blend-mode",
  "transform",
  "transform-origin",
  "transform-box",
  "clip-path",
  "overflow",
  "overflow-x",
  "overflow-y",
  "visibility",
  "fill",
  "fill-opacity",
  "fill-rule",
  "stroke",
  "stroke-opacity",
  "stroke-width",
  "stroke-dasharray",
  "stroke-dashoffset",
  "stroke-linecap",
  "stroke-linejoin",
  "stroke-miterlimit",
  "vector-effect",
  "paint-order",
  "text-anchor",
  "dominant-baseline",
  "stop-color",
  "stop-opacity",
  "marker-start",
  "marker-mid",
  "marker-end",
  "object-fit",
  "object-position",
  "list-style",
  "list-style-type",
  "border-collapse",
  "border-spacing",
  "content",
  "cursor",
] as const;

type ElementCaptureGeometry = {
  width: number;
  height: number;
  /** See `collapsedTopMargin`. */
  shift: number;
  style: Record<string, string>;
};

export type RasterizeElement = typeof toPng;

export type CaptureRegion = { x: number; y: number; width: number; height: number };

export async function captureElementRaster(
  element: HTMLElement,
  backgroundColor: string,
  captureFullOutput: boolean,
  signal?: AbortSignal,
  rasterize: RasterizeElement = toPng,
  region?: CaptureRegion,
): Promise<HTMLImageElement> {
  const ownerDocument = element.ownerDocument;
  throwIfCaptureAborted(signal, ownerDocument);
  const geometry = elementCaptureGeometry(element, captureFullOutput);
  if (region) {
    geometry.style = {
      ...geometry.style,
      width: `${geometry.width}px`,
      height: `${geometry.height}px`,
      margin: "0",
      maxWidth: "none",
      position: "relative",
      inset: "auto",
      top: "0",
      left: "0",
      right: "auto",
      bottom: "auto",
      transform: `translate(${-region.x}px, ${-region.y - geometry.shift}px)`,
      transformOrigin: "top left",
    };
    geometry.width = region.width;
    geometry.height = region.height;
  }
  assertCapturableIframes(element);
  const raster = captureRasterSize(geometry.width, geometry.height);
  let dataUrl: string;
  try {
    dataUrl = await rasterize(element, {
      backgroundColor,
      width: geometry.width,
      height: geometry.height,
      canvasWidth: raster.width,
      canvasHeight: raster.height,
      pixelRatio: 1,
      imagePlaceholder: TRANSPARENT_PIXEL,
      includeStyleProperties: [...CAPTURE_STYLE_PROPERTIES],
      extraStyleContent: HIDE_SCROLLBARS,
      filter: shouldCaptureNode,
      style: geometry.style,
    });
  } catch (error) {
    // A browser withholds the pixels of media from another origin served
    // without CORS, and its SecurityError names an internal canvas. An iframe
    // that became inaccessible during capture raises one as well, so it keeps
    // the iframe reason.
    if (parseErrorCause(error)?.name === "SecurityError") {
      assertCapturableIframes(element);
      throw ownerError(
        ownerDocument,
        "Output contains media from another origin that cannot be captured",
      );
    }
    throw error;
  }
  throwIfCaptureAborted(signal, ownerDocument);
  assertCapturableIframes(element);
  return loadRasterImage(ownerDocument, dataUrl, signal);
}

function elementCaptureGeometry(
  element: HTMLElement,
  captureFullOutput: boolean,
): ElementCaptureGeometry {
  const metrics = outputContentMetrics(element);
  const shift = collapsedTopMargin(element);
  if (captureFullOutput) {
    return {
      width: metrics.width,
      height: metrics.height,
      shift,
      style: {
        maxHeight: "none",
        overflow: "visible",
        ...(shift > 0 && { transform: `translate(0px, ${-shift}px)` }),
      },
    };
  }
  const viewportWidth = Math.max(metrics.bounds.width / metrics.scaleX, 1);
  const viewportHeight = Math.max(metrics.bounds.height / metrics.scaleY, 1);
  return {
    width: viewportWidth,
    height: viewportHeight,
    shift,
    style: {
      width: `${metrics.width}px`,
      height: `${metrics.height}px`,
      maxWidth: "none",
      maxHeight: "none",
      overflow: "visible",
      position: "relative",
      inset: "auto",
      top: "0",
      left: "0",
      right: "auto",
      bottom: "auto",
      transform: `translate(${-metrics.scrollLeft}px, ${-metrics.scrollTop - shift}px)`,
      transformOrigin: "top left",
    },
  };
}

/**
 * How far the top margins of an element's first descendants reach above it.
 * On the page they collapse through its top edge, so its content starts at
 * that edge. The rasterizer renders the element as the root of its own
 * document, which keeps those margins inside and would shift every pixel of
 * the image down by this much.
 */
function collapsedTopMargin(element: HTMLElement): number {
  const window = ownerWindow(element.ownerDocument);
  const bounds = element.getBoundingClientRect();
  const scale = element.offsetHeight > 0 ? bounds.height / element.offsetHeight : 1;
  let reach = 0;
  let current = firstFlowChild(element, window);
  for (let depth = 0; current && depth < 32; depth += 1) {
    const offset = (current.getBoundingClientRect().top - bounds.top) / scale + element.scrollTop;
    const margin = Number.parseFloat(window.getComputedStyle(current).marginTop) || 0;
    reach = Math.max(reach, margin - offset);
    current = firstFlowChild(current, window);
  }
  return reach;
}

/** The first child that takes part in block layout, looking through `display: contents`. */
function firstFlowChild(element: Element, window: Window): Element | null {
  for (const child of element.children) {
    const style = window.getComputedStyle(child);
    if (style.display === "none") {
      continue;
    }
    if (style.display === "contents") {
      const inner = firstFlowChild(child, window);
      if (inner) {
        return inner;
      }
      continue;
    }
    if (style.position === "absolute" || style.position === "fixed" || style.float !== "none") {
      continue;
    }
    return child;
  }
  return null;
}

export function resolveCaptureBackground(element: Element): string {
  const window = ownerWindow(element.ownerDocument);
  let current: Element | null = element;
  while (current) {
    const color = window.getComputedStyle(current).backgroundColor;
    if (color && color !== "transparent" && color !== "rgba(0, 0, 0, 0)") {
      return color;
    }
    current = parentElementAcrossShadow(current);
  }
  const darkMode = window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
  return darkMode ? "#111113" : "#ffffff";
}

/**
 * Leave out Lens's own surfaces, and images with no source, which draw
 * nothing. CodeMirror places empty images beside inline widgets, and the
 * rasterizer would load the page itself for an empty source and fail.
 */
export function shouldCaptureNode(node: Node): boolean {
  const ownerDocument = node.ownerDocument;
  if (!ownerDocument) {
    return true;
  }
  if (!isElement(node)) {
    return true;
  }
  if (
    node.localName === "img" &&
    node.namespaceURI === "http://www.w3.org/1999/xhtml" &&
    !node.getAttribute("src") &&
    !node.getAttribute("srcset")
  ) {
    return false;
  }
  return !node.closest("[data-marimo-lens-ui]");
}

export function assertCapturableIframes(root: Element): void {
  const visit = (element: Element) => {
    if (isIFrameElement(element)) {
      let body: HTMLElement | null;
      try {
        body = element.contentDocument?.body ?? null;
      } catch {
        throw ownerError(
          element.ownerDocument,
          "Output contains iframe content that cannot be captured",
        );
      }
      if (!body) {
        throw ownerError(
          element.ownerDocument,
          "Output contains iframe content that cannot be captured",
        );
      }
      visit(body);
      return;
    }
    for (const child of element.children) {
      visit(child);
    }
    if (element.shadowRoot) {
      for (const child of element.shadowRoot.children) {
        visit(child);
      }
    }
  };
  visit(root);
}

async function loadRasterImage(
  ownerDocument: Document,
  dataUrl: string,
  signal?: AbortSignal,
): Promise<HTMLImageElement> {
  throwIfCaptureAborted(signal, ownerDocument);
  return new Promise((resolve, reject) => {
    const window = ownerWindow(ownerDocument);
    const image = new window.Image();
    const cleanup = () => signal?.removeEventListener("abort", abort);
    const abort = () => {
      cleanup();
      image.src = "";
      try {
        throwIfCaptureAborted(signal, ownerDocument);
      } catch (error) {
        reject(error);
      }
    };
    image.addEventListener(
      "load",
      () => {
        cleanup();
        resolve(image);
      },
      { once: true },
    );
    image.addEventListener(
      "error",
      () => {
        cleanup();
        reject(ownerError(ownerDocument, "Captured image could not be decoded"));
      },
      { once: true },
    );
    signal?.addEventListener("abort", abort, { once: true });
    image.src = dataUrl;
  });
}

function isElement(node: Node): node is Element {
  return node.nodeType === node.ELEMENT_NODE;
}

function isIFrameElement(element: Element): element is HTMLIFrameElement {
  return element.localName === "iframe" && element.namespaceURI === "http://www.w3.org/1999/xhtml";
}
