import type { SelectionTarget, TargetSelector } from "@marimo-lens/protocol";

import { CAPTURE_CONTEXT_ATTRIBUTE } from "@marimo-lens/protocol";

import type {
  InteractionSurface,
  InteractionSurfaceOptions,
} from "@/notebook/interaction-documents";
import type { ContentListener } from "@/notebook/notebook-layout";
import type { NotebookSurface, ReceiptPlacement } from "@/notebook/notebook-surface";
import type { TargetSurface } from "@/notebook/target-surface";
import type { OutputCell, ViewportPoint } from "@/notebook/types";
import type { ViewConfig } from "@/notebook/view-config";
import type { ViewportBounds } from "@/notebook/viewport";

import { iframeAtPoint, observeInteractionSurfaces } from "@/notebook/interaction-documents";
import { NotebookLayout } from "@/notebook/notebook-layout";
import { isShadowRoot, containsOpenTree, composedParent } from "@/notebook/open-tree";
import {
  deepestElementAtPoint,
  registerLensHostOutput,
  structuralOutputLookup,
  visibleOutput,
} from "@/notebook/output-roots";
import {
  getTargetSurface,
  listTargetSurfaces,
  resolveTargetSurfaces,
  targetFromElement,
  targetFromEvent,
  validateTargetSelector,
} from "@/notebook/selection-target";
import { RECEIPT_HOST_ATTRIBUTE } from "@/notebook/surface-placement";
import { targetInfo } from "@/notebook/target-info";
import { isHTMLElement } from "@/notebook/target-surface";
import { WHOLE_DOCUMENT, viewBounds } from "@/notebook/view-config";
import { intersectBounds, windowViewportBounds } from "@/notebook/viewport";

export type { ContentListener };

const PAINT_FALLBACK_MS = 100;

export class NotebookDomAdapter {
  readonly document: Document;
  readonly window: Window & typeof globalThis;

  #pane: HTMLElement | null = null;
  readonly #layout: NotebookLayout;
  readonly #view: ViewConfig;
  #selector: TargetSelector;
  #publishedSelector: TargetSelector = null;
  readonly #surfaceRestarts = new Set<() => void>();
  #uiRoot: ShadowRoot | null = null;

  /**
   * `view` bounds every target this adapter discovers, resolves, captures,
   * reveals, or places a receipt beside to one rendered view's content.
   */
  constructor(
    ownerDocument: Document,
    private readonly surface: NotebookSurface,
    view: ViewConfig = WHOLE_DOCUMENT,
  ) {
    this.document = ownerDocument;
    this.#view = view;
    this.#selector = view.pick ?? null;
    const ownerWindow = ownerDocument.defaultView;
    if (!ownerWindow) {
      throw new Error("Lens requires a browser window");
    }
    this.window = ownerWindow;
    this.#layout = new NotebookLayout({
      document: ownerDocument,
      window: ownerWindow,
      surface,
      pane: () => this.#pane,
      uiRoot: () => this.#uiRoot,
      selector: () => this.#selector,
      viewContains: () => this.#viewContains(),
      listTargets: () => this.listTargets(),
    });
  }

  get uiRoot(): Document | ShadowRoot {
    return this.#uiRoot ?? this.document;
  }

  registerUiRoot(root: ShadowRoot): () => void {
    if (root.ownerDocument !== this.document || this.#uiRoot) {
      throw new Error("Lens UI requires one root in its owning document");
    }
    this.#uiRoot = root;
    const { host } = root;
    host.toggleAttribute("data-marimo-lens-pane", this.#pane !== null);
    const mount = () => (this.#viewportRoot() ?? this.document.body).append(host);
    mount();
    this.document.addEventListener("fullscreenchange", mount);
    const stopClip = this.#pane && isHTMLElement(host) ? this.#clipToPane(host) : null;
    return () => {
      this.document.removeEventListener("fullscreenchange", mount);
      stopClip?.();
      host.remove();
      if (this.#uiRoot === root) {
        this.#uiRoot = null;
      }
    };
  }

  #clipToPane(host: HTMLElement): () => void {
    const clip = () => {
      const pane = this.viewportBounds();
      // Fixed surfaces use client coordinates even before the shadow stylesheet loads.
      host.style.setProperty(
        "--marimo-lens-pane-clip",
        `inset(${pane.top}px calc(100% - ${pane.right}px) calc(100% - ${pane.bottom}px) ${pane.left}px)`,
      );
    };
    clip();
    return this.subscribeViewport(clip);
  }

  get activeElement(): Element | null {
    let element = this.document.activeElement;
    while (element?.shadowRoot?.activeElement) {
      element = element.shadowRoot.activeElement;
    }
    return element;
  }

  #viewportRoot(): HTMLElement | null {
    const fullscreen = this.surface.fullscreen(this.document);
    return isHTMLElement(fullscreen) && (!this.#pane || containsOpenTree(this.#pane, fullscreen))
      ? fullscreen
      : this.#pane;
  }

  /** The visible fullscreen output, host pane, or visual viewport. */
  viewportBounds(): ViewportBounds {
    const windowBounds = windowViewportBounds(this.window);
    const pane = this.#viewportRoot()?.getBoundingClientRect();
    if (!pane) {
      return windowBounds;
    }
    // A collapsed or offscreen pane leaves no area for Lens UI.
    return (
      intersectBounds(windowBounds, pane) ??
      new this.window.DOMRect(windowBounds.left, windowBounds.top, 0, 0)
    );
  }

  #controls(bounds?: ViewportBounds) {
    return this.#pane && this.#viewportRoot() === this.#pane
      ? this.surface.controls(this.document, bounds ?? this.viewportBounds())
      : null;
  }

  // marimo renders its floating controls above the pane that Lens paints in.
  layoutBounds(): ViewportBounds {
    const bounds = this.viewportBounds();
    const controls = this.#controls(bounds);
    if (!controls) {
      return bounds;
    }
    const { left, bottom } = bounds;
    let { top, right } = bounds;
    const { column, row, outline, gap } = controls;
    for (const side of [column, outline]) {
      if (side) {
        right = Math.max(left, Math.min(right, side.left - gap));
      }
    }
    if (row) {
      top = Math.min(bottom, row.bottom + gap);
    }
    return new this.window.DOMRect(left, top, right - left, bottom - top);
  }

  controlColumn(): { rect: DOMRect; gap: number } | null {
    const controls = this.#controls();
    return controls?.column ? { rect: controls.column, gap: controls.gap } : null;
  }

  floatingControls(): Array<DOMRect> {
    const controls = this.#controls();
    if (!controls) {
      return [];
    }
    const { column, row, outline, gap } = controls;
    return [column, row, outline].flatMap((rect) =>
      rect
        ? new this.window.DOMRect(
            rect.left - gap,
            rect.top - gap,
            rect.width + 2 * gap,
            rect.height + 2 * gap,
          )
        : [],
    );
  }

  registerHost(host: Element): () => void {
    this.#pane = this.surface.pane(host);
    const releaseOutput = registerLensHostOutput(host, this.surface);
    return () => {
      releaseOutput();
      this.#pane = null;
    };
  }

  // Resolve with the new selector during render. Publish it after React commits.
  setSelector(selector: TargetSelector): void {
    if (this.#view.error) {
      throw this.#view.error;
    }
    if (this.#view.pick !== undefined || this.#selector === selector) {
      return;
    }
    validateTargetSelector(this.document, selector);
    this.#selector = selector;
  }

  /** Refresh layout listeners and interaction surfaces after the selector changed. */
  publishSelector(): void {
    if (this.#publishedSelector === this.#selector) {
      return;
    }
    this.#publishedSelector = this.#selector;
    for (const restart of this.#surfaceRestarts) {
      restart();
    }
    this.#layout.publishSelector();
  }

  targetFromEvent(event: Event): TargetSurface | null {
    const surface = targetFromEvent(event, this.#selector, this.surface, this.#viewContains());
    return surface && this.#visibleInFullscreen(surface.element) ? surface : null;
  }

  targetFromElement(element: Element | null): TargetSurface | null {
    const surface = targetFromElement(element, this.#selector, this.surface, this.#viewContains());
    return surface && this.#visibleInFullscreen(surface.element) ? surface : null;
  }

  /**
   * The declared capture context of a DOM target inside the view, or the
   * target itself. A widget without a content root or source key lets image
   * capture choose nearby context on its own.
   */
  captureContext(element: HTMLElement): HTMLElement | "auto" {
    const context = element.closest<HTMLElement>(`[${CAPTURE_CONTEXT_ATTRIBUTE}]`);
    if (!context) {
      return this.#view.root === null && this.#view.sourceKey === undefined ? "auto" : element;
    }
    return context === this.document.body ||
      context === this.document.documentElement ||
      !this.inView(context)
      ? element
      : context;
  }

  getTarget(target: SelectionTarget): TargetSurface | null {
    const surface = getTargetSurface(
      this.document,
      target,
      this.#selector,
      this.surface,
      this.#includes(),
    );
    return surface && this.#visibleInFullscreen(surface.element) ? surface : null;
  }

  /** Resolve every target in one pass, in order, as `getTarget` resolves one. */
  resolveTargets(targets: ReadonlyArray<SelectionTarget>): Array<TargetSurface | null> {
    return resolveTargetSurfaces(
      this.document,
      targets,
      this.#selector,
      this.surface,
      this.#includes(),
    ).map((surface) => (surface && this.#visibleInFullscreen(surface.element) ? surface : null));
  }

  listTargets(): Array<TargetSurface> {
    return listTargetSurfaces(
      this.document,
      this.#selector,
      this.surface,
      this.#viewContains(),
    ).filter(({ element }) => this.#visibleInFullscreen(element));
  }

  /**
   * Whether `element` lies in this view's content root and notebook source,
   * where Lens may resolve a target or place its own content.
   */
  inView(element: Element): boolean {
    return this.#viewContains()(element);
  }

  /** The view's bounds, resolved once for one synchronous pass. */
  #viewContains(): (element: Element) => boolean {
    return viewBounds(this.#view, this.document).contains;
  }

  /** Elements inside the view that the fullscreen output, if any, shows. */
  #includes(): (element: Element) => boolean {
    const inView = this.#viewContains();
    return (element) => inView(element) && this.#visibleInFullscreen(element);
  }

  #visibleInFullscreen(element: Element): boolean {
    const fullscreen = this.surface.fullscreen(this.document);
    return !fullscreen || containsOpenTree(fullscreen, element);
  }

  contentRevision(target: HTMLElement): number {
    return this.#layout.contentRevision(target);
  }

  getOutputCell(outputCellId: string): OutputCell | null {
    return visibleOutput(this.document, outputCellId, this.surface, this.#includes());
  }

  getCell(cellId: string): HTMLElement | null {
    const element = this.surface.cell(this.document, cellId);
    return element && this.#includes()(element) ? element : null;
  }

  codeContent(cellId: string): Element | null {
    const cell = this.getCell(cellId);
    return cell ? this.surface.codeContent(cell) : null;
  }

  cellName(cellId: string): string | null {
    return this.surface.cellName(this.document, cellId);
  }

  describeTarget(target: Pick<TargetSurface, "target" | "element">) {
    return targetInfo(target, this.surface);
  }

  /**
   * Create a receipt host. A host at a cell names that cell in
   * `data-marimo-lens-cell-host`, and one at a DOM target names no cell.
   */
  createReceiptHost(cellId: string | null): HTMLElement {
    const host = this.surface.createReceiptHost(this.document);
    host.setAttribute("data-marimo-lens-ui", "");
    host.setAttribute(RECEIPT_HOST_ATTRIBUTE, cellId === null ? "target" : "cell");
    if (cellId !== null) {
      host.setAttribute("data-marimo-lens-cell-host", cellId);
    }
    return host;
  }

  /** Place each receipt beside its cell's output or code inside the view, or remove it. */
  placeReceipts(placements: Iterable<ReceiptPlacement>): void {
    const inView = this.#viewContains();
    const output = structuralOutputLookup(this.document, this.surface, inView);
    for (const placement of placements) {
      this.surface.placeReceipt(placement, () => output(placement.cellId));
      const parent = placement.host.parentElement;
      if (parent && !inView(parent)) {
        placement.host.remove();
      }
    }
  }

  codeGesture(element: HTMLElement, start: ViewportPoint, end: ViewportPoint) {
    return this.surface.codeAt(element)?.gesture(start, end) ?? null;
  }

  releaseEditorFocus(): void {
    const active = this.activeElement;
    if (isHTMLElement(active) && this.surface.isEditor(active)) {
      active.blur();
    }
  }

  /** Move a covered output just beyond the sheet, keeping the notebook's scroll context. */
  revealBesideSheet(target: HTMLElement, sheet: DOMRect): void {
    const bounds = target.getBoundingClientRect();
    if (bounds.bottom <= sheet.top || bounds.top >= sheet.bottom) {
      return;
    }
    const view = this.viewportBounds();
    if (bounds.height + 12 > Math.max(sheet.top - view.top, view.bottom - sheet.bottom)) {
      return;
    }
    const above = sheet.top - view.top >= view.bottom - sheet.bottom;
    const top = above ? bounds.bottom - sheet.top + 12 : bounds.top - sheet.bottom - 12;
    for (let node = composedParent(target); node; node = composedParent(node)) {
      if (
        node.scrollHeight > node.clientHeight &&
        /^(auto|scroll)$/.test(this.window.getComputedStyle(node).overflowY)
      ) {
        node.scrollBy({ top, behavior: "instant" });
        return;
      }
    }
    this.window.scrollBy({ top, behavior: "instant" });
  }

  stopScroll(target: HTMLElement): void {
    let node: Node | null = target;
    while (node) {
      if (isHTMLElement(node)) {
        node.scrollTo({ top: node.scrollTop, left: node.scrollLeft, behavior: "instant" });
      }
      node = node.parentNode ?? (isShadowRoot(node) ? node.host : null);
    }
  }

  deepestElementAtPoint(x: number, y: number): Element | null {
    return deepestElementAtPoint(this.document, x, y);
  }

  iframeAtPoint(point: { x: number; y: number }, target: TargetSurface): HTMLIFrameElement | null {
    return iframeAtPoint(point, target.element);
  }

  observeInteractionSurfaces(
    options: Omit<InteractionSurfaceOptions, "targetRoots">,
    attach: (surface: InteractionSurface) => () => void,
  ): () => void {
    const observe = () =>
      observeInteractionSurfaces(
        this.document,
        { ...options, targetRoots: () => this.listTargets().map(({ element }) => element) },
        attach,
      );
    let stop = observe();
    // A new selector changes which targets, and so which frames, carry surfaces.
    const restart = () => {
      stop();
      stop = observe();
    };
    this.#surfaceRestarts.add(restart);
    return () => {
      this.#surfaceRestarts.delete(restart);
      stop();
    };
  }

  afterNextPaint(signal: AbortSignal): Promise<void> {
    return new Promise((resolve, reject) => {
      const cancel = () =>
        reject(
          signal.reason ?? new this.window.DOMException("Operation was canceled", "AbortError"),
        );
      if (signal.aborted) {
        cancel();
        return;
      }
      // Hidden documents can suspend animation frames and timers.
      if (this.document.hidden) {
        resolve();
        return;
      }

      let frame = 0;
      const finish = () => {
        this.window.cancelAnimationFrame(frame);
        this.window.clearTimeout(fallback);
        signal.removeEventListener("abort", finish);
        if (signal.aborted) {
          cancel();
        } else {
          resolve();
        }
      };
      signal.addEventListener("abort", finish, { once: true });
      // A visible document can still miss a frame while its renderer is suspended.
      const fallback = this.window.setTimeout(finish, PAINT_FALLBACK_MS);
      frame = this.window.requestAnimationFrame(finish);
    });
  }

  subscribeLayout(listener: () => void): () => void {
    return this.#layout.subscribeLayout(listener);
  }

  /** Scrolling and pane movement change layout while keeping the same targets. */
  subscribeContent(listener: ContentListener): () => void {
    return this.#layout.subscribeContent(listener);
  }

  subscribeReceiptPlacement(listener: () => void): () => void {
    return this.#layout.subscribeReceiptPlacement(listener);
  }

  subscribeViewport(listener: () => void): () => void {
    return this.#layout.subscribeViewport(listener);
  }

  dispose(): void {
    this.#layout.dispose();
  }
}
