import type { TargetSelector } from "@marimo-lens/protocol";

import { TARGET_METADATA_ATTRIBUTES } from "@marimo-lens/protocol";

import type { NotebookSurface } from "./notebook-surface";
import type { TargetSurface } from "./target-surface";

import { scanOpenTree } from "./interaction-documents";
import { composedClosest, containsOpenTree, isElement, someOpenTreeElement } from "./open-tree";
import {
  containsLensHost,
  DECLARED_OUTPUT_ATTRIBUTE,
  DECLARED_OUTPUT_SELECTOR,
  outputRoots,
} from "./output-roots";
import { DECLARED_TARGET_SELECTOR, isHTMLElement, isLensUi, TARGET_SCOPE } from "./target-surface";
import { VIEW_SOURCE_ATTRIBUTE } from "./view-config";

const TARGET_ATTRIBUTES = new Set<string>([
  ...TARGET_METADATA_ATTRIBUTES,
  DECLARED_OUTPUT_ATTRIBUTE,
  VIEW_SOURCE_ATTRIBUTE,
  "data-marimo-lens-target",
  "data-marimo-lens-scope",
  "id",
]);

type LayoutSource = {
  document: Document;
  window: Window & typeof globalThis;
  surface: NotebookSurface;
  pane(): HTMLElement | null;
  uiRoot(): ShadowRoot | null;
  selector(): TargetSelector;
  viewContains(): (element: Element) => boolean;
  listTargets(): Array<TargetSurface>;
};

type Listener = () => void;
// A null change invalidates every target, as after a resize or selector change.
export type ContentListener = (changed: ReadonlyArray<Node> | null) => void;

export class NotebookLayout {
  readonly #layout = new Set<Listener>();
  readonly #content = new Set<ContentListener>();
  readonly #placement = new Set<Listener>();
  readonly #viewport = new Set<Listener>();
  #stopLayout: (() => void) | null = null;
  #stopViewport: (() => void) | null = null;
  #revision = 0;
  readonly #revisions = new WeakMap<HTMLElement, number>();

  constructor(private readonly source: LayoutSource) {}

  contentRevision(target: HTMLElement): number {
    // Geometry changes retain the descendant chosen for a scroll attachment.
    return this.#revisions.get(target) ?? 0;
  }

  publishSelector(): void {
    this.#content.forEach((listener) => listener(null));
    this.#layout.forEach((listener) => listener());
  }

  subscribeLayout(listener: Listener): () => void {
    return this.#subscribe(this.#layout, listener);
  }

  subscribeContent(listener: ContentListener): () => void {
    return this.#subscribe(this.#content, listener);
  }

  subscribeReceiptPlacement(listener: Listener): () => void {
    return this.#subscribe(this.#placement, listener);
  }

  #subscribe<T>(listeners: Set<T>, listener: T): () => void {
    listeners.add(listener);
    this.#stopLayout ??= this.#observeLayout();
    let released = false;
    return () => {
      if (released) {
        return;
      }
      released = true;
      listeners.delete(listener);
      if (!this.#layout.size && !this.#content.size && !this.#placement.size) {
        this.#stopLayout?.();
        this.#stopLayout = null;
      }
    };
  }

  subscribeViewport(listener: Listener): () => void {
    this.#viewport.add(listener);
    this.#stopViewport ??= this.#observeViewport();
    let released = false;
    return () => {
      if (released) {
        return;
      }
      released = true;
      this.#viewport.delete(listener);
      if (!this.#viewport.size) {
        this.#stopViewport?.();
        this.#stopViewport = null;
      }
    };
  }

  dispose(): void {
    this.#layout.clear();
    this.#content.clear();
    this.#placement.clear();
    this.#viewport.clear();
    this.#stopLayout?.();
    this.#stopLayout = null;
    this.#stopViewport?.();
    this.#stopViewport = null;
  }

  #observeLayout(): () => void {
    const { window, document, surface } = this.source;
    let frame = 0;
    let topologyDirty = false;
    let placementDirty = false;
    let changed: Array<Node> | null | undefined;
    const publishLayout = () => this.#layout.forEach((listener) => listener());
    const schedule = () => {
      if (frame) {
        return;
      }
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        if (topologyDirty) {
          topologyDirty = false;
          syncTopology();
        }
        // Resolve targets before placing receipts and markers on them.
        if (changed !== undefined) {
          const nodes = changed;
          changed = undefined;
          this.#content.forEach((listener) => listener(nodes));
        }
        if (placementDirty) {
          placementDirty = false;
          this.#placement.forEach((listener) => listener());
        }
        publishLayout();
      });
    };
    const scheduleContent = (nodes: ReadonlyArray<Node> | null = null) => {
      if (nodes === null) {
        changed = null;
      } else if (changed !== null) {
        (changed ??= []).push(...nodes);
      }
      schedule();
    };

    let observedOutputs = new Set<HTMLElement>();
    let observedShadows = new Set<ShadowRoot>();
    let contentRoots: Array<HTMLElement> = [];
    const invalidateContent = (targets?: ReadonlyArray<Node>) => {
      const revision = ++this.#revision;
      for (const output of observedOutputs) {
        if (!targets || targets.some((target) => related(output, target))) {
          this.#revisions.set(output, revision);
        }
      }
    };
    const fullscreenChanged = () => scheduleContent();
    const resized = () => {
      placementDirty = true;
      invalidateContent();
      scheduleContent();
    };
    const scrolled = (event: Event) => {
      if (isElement(event.target)) {
        invalidateContent([event.target]);
      }
      schedule();
    };
    window.addEventListener("resize", resized);
    window.addEventListener("scroll", scrolled, true);
    document.addEventListener("fullscreenchange", fullscreenChanged);
    // Pane geometry can move every target while leaving its content intact.
    const stopViewport = this.subscribeViewport(() => {
      if (!frame) {
        publishLayout();
      }
    });

    const mutationObserver = new window.MutationObserver((records) => {
      const ui = this.source.uiRoot();
      records = records.filter((record) => record.target.getRootNode() !== ui);
      if (!records.length) {
        return;
      }
      placementDirty ||=
        this.#placement.size > 0 && records.some((record) => surface.receiptEditorChanged(record));
      const selector = this.source.selector();
      const topology = changesTopology(records, surface, selector);
      if (!topology && !affectsContent(records, this.source, contentRoots, selector)) {
        // Even a change to notebook chrome can move the targets below it.
        schedule();
        return;
      }
      const targets = records.map(({ target }) => target);
      invalidateContent(targets);
      const regroup =
        topology ||
        records.some(
          (record) =>
            record.type === "attributes" && (selector !== null || inDomRegion(record.target)),
        );
      if (regroup) {
        topologyDirty = true;
        placementDirty = true;
      }
      scheduleContent(regroup ? null : targets);
    });
    const mutationOptions = {
      attributes: true,
      characterData: true,
      childList: true,
      subtree: true,
    };
    const resizeObserver = new window.ResizeObserver((entries) => {
      const targets = entries.map(({ target }) => target);
      invalidateContent(targets);
      scheduleContent(targets);
    });
    const syncTopology = () => {
      const inView = this.source.viewContains();
      // Hidden outputs can become visible through CSS. An outputless cell
      // needs resize observation, but typing in its editor changes no target.
      contentRoots = [];
      for (const { root, element } of outputRoots(document, surface)) {
        if (!containsLensHost(root) && inView(root)) {
          contentRoots.push(element);
        }
      }
      const outputs = new Set(contentRoots);
      for (const { target, element } of this.source.listTargets()) {
        outputs.add(element);
        if (target.kind === "dom") {
          contentRoots.push(element);
        }
      }
      for (const output of observedOutputs) {
        if (!outputs.has(output)) {
          resizeObserver.unobserve(output);
        }
      }
      for (const output of outputs) {
        if (!observedOutputs.has(output)) {
          this.#revisions.set(output, this.#revision);
          resizeObserver.observe(output);
        }
      }
      observedOutputs = outputs;

      const shadows = new Set(scanOpenTree(document.body).shadows);
      let removed = false;
      for (const shadow of observedShadows) {
        if (!shadows.has(shadow)) {
          shadow.removeEventListener("scroll", scrolled, true);
          removed = true;
        }
      }
      // MutationObserver can disconnect only from all its roots at once.
      if (removed) {
        mutationObserver.disconnect();
        mutationObserver.observe(document.body, mutationOptions);
      }
      for (const shadow of shadows) {
        if (!observedShadows.has(shadow)) {
          shadow.addEventListener("scroll", scrolled, true);
        }
        if (removed || !observedShadows.has(shadow)) {
          mutationObserver.observe(shadow, mutationOptions);
        }
      }
      observedShadows = shadows;
    };
    resizeObserver.observe(document.body);
    mutationObserver.observe(document.body, mutationOptions);
    syncTopology();

    return () => {
      if (frame) {
        window.cancelAnimationFrame(frame);
      }
      mutationObserver.disconnect();
      resizeObserver.disconnect();
      for (const shadow of observedShadows) {
        shadow.removeEventListener("scroll", scrolled, true);
      }
      stopViewport();
      window.removeEventListener("resize", resized);
      window.removeEventListener("scroll", scrolled, true);
      document.removeEventListener("fullscreenchange", fullscreenChanged);
    };
  }

  #observeViewport(): () => void {
    const { window, document } = this.source;
    let frame = 0;
    const schedule = () => {
      if (!frame) {
        frame = window.requestAnimationFrame(() => {
          frame = 0;
          this.#viewport.forEach((listener) => listener());
        });
      }
    };
    const pane = this.source.pane();
    const observer = new window.ResizeObserver(schedule);
    if (pane) {
      observer.observe(pane);
    }
    document.addEventListener("fullscreenchange", schedule);
    window.addEventListener("resize", schedule);
    window.visualViewport?.addEventListener("resize", schedule);
    window.visualViewport?.addEventListener("scroll", schedule);
    return () => {
      if (frame) {
        window.cancelAnimationFrame(frame);
      }
      observer.disconnect();
      document.removeEventListener("fullscreenchange", schedule);
      window.removeEventListener("resize", schedule);
      window.visualViewport?.removeEventListener("resize", schedule);
      window.visualViewport?.removeEventListener("scroll", schedule);
    };
  }
}

function changesTopology(
  records: ReadonlyArray<MutationRecord>,
  surface: NotebookSurface,
  selector: TargetSelector,
): boolean {
  const selectors = [
    DECLARED_OUTPUT_SELECTOR,
    surface.nativeOutputSelector,
    surface.topologySelector,
    DECLARED_TARGET_SELECTOR,
    TARGET_SCOPE,
    selector,
  ]
    .filter(Boolean)
    .join(", ");
  const holdsTopology = (node: Node) =>
    isElement(node) &&
    !node.hasAttribute("data-marimo-lens-ui") &&
    (node.matches(selectors) ||
      node.querySelector(selectors) !== null ||
      inDomRegion(node) ||
      node.shadowRoot !== null ||
      someOpenTreeElement(node, (element) => element.shadowRoot !== null));
  return records.some(({ type, attributeName, target, addedNodes, removedNodes }) => {
    if (type === "childList") {
      return [...addedNodes, ...removedNodes].some(holdsTopology);
    }
    // A busy subtree drops out of the content roots until it finishes loading.
    return (
      attributeName !== null &&
      (TARGET_ATTRIBUTES.has(attributeName) ||
        surface.topologyAttributes.has(attributeName) ||
        (attributeName === "aria-busy" && holdsTopology(target)))
    );
  });
}

function affectsContent(
  records: ReadonlyArray<MutationRecord>,
  source: LayoutSource,
  roots: ReadonlyArray<HTMLElement>,
  selector: TargetSelector,
): boolean {
  let current: Array<TargetSurface> | undefined;
  return records.some(({ target }) => {
    const element = isElement(target) ? target : target.parentElement;
    if (!isHTMLElement(element) || isLensUi(element)) {
      return false;
    }
    if (
      composedClosest(element, DECLARED_OUTPUT_SELECTOR) ||
      source.surface.mutationKind(element) === "content" ||
      roots.some((root) => related(root, element))
    ) {
      return true;
    }
    if (selector === null && !inDomRegion(element)) {
      return false;
    }
    current ??= source.listTargets();
    return current.some((root) => related(root.element, element));
  });
}

function related(a: Node, b: Node): boolean {
  return containsOpenTree(a, b) || containsOpenTree(b, a);
}

function inDomRegion(node: Node): boolean {
  if (!isElement(node)) {
    return false;
  }
  if (node.closest(TARGET_SCOPE)) {
    return true;
  }
  try {
    return node.closest(DECLARED_TARGET_SELECTOR) !== null;
  } catch {
    return false;
  }
}
