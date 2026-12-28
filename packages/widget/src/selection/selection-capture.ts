import type { CaptureResult } from "@marimo-lens/image-capture";
import type { ImageAction, LensState, Selection } from "@marimo-lens/protocol";

import { captureSelectionSnapshot } from "@marimo-lens/image-capture";
import { isAbortCause, isAgentMark } from "@marimo-lens/protocol";

import type { LensProtocol } from "@/anywidget/lens-protocol";
import type { NotebookDomAdapter } from "@/notebook/notebook-dom";

import { partIdentity } from "@/notebook/part-identity";
import { anchorCenter, currentAnchor, sameAnchor } from "@/selection/anchor";
import { anchorOnFrameIn } from "@/selection/anchor-frame";
import { collectDomHint, elementUnder, selectedElement } from "@/selection/dom-hint";
import { markHex } from "@/selection/mark-color";

import type { Mutation, Revision } from "./revisioned-mutations";

export type SelectionSnapshotCapture = typeof captureSelectionSnapshot;

const TARGET_CHANGED = "The target changed before snapshot capture completed.";

export type SelectionCaptureJob = {
  ticket: symbol;
  controller: AbortController;
  started: boolean;
};

/** A selection drawn here that the kernel does not hold yet, and its image once captured. */
type Drawing = {
  output: HTMLElement;
  detailElement: Element;
  /** The label its image shows, which the kernel settles when it creates the selection. */
  label: string;
  image: CaptureResult | null;
};

export class SelectionCapture {
  readonly #stateRef: { current: LensState };
  readonly #dom: NotebookDomAdapter;
  readonly #protocol: LensProtocol;
  readonly #currentSignal: () => AbortSignal;
  readonly #revise: (revision: Revision) => Promise<void>;
  readonly #mutate: (mutation: Mutation) => void;
  readonly #announce: (message: string) => void;
  readonly #captureSnapshot: SelectionSnapshotCapture;
  readonly #jobs = new Map<string, SelectionCaptureJob>();
  readonly #drawings = new Map<string, Drawing>();

  constructor(options: {
    stateRef: { current: LensState };
    dom: NotebookDomAdapter;
    protocol: LensProtocol;
    currentSignal: () => AbortSignal;
    revise: (revision: Revision) => Promise<void>;
    mutate: (mutation: Mutation) => void;
    announce: (message: string) => void;
    captureSnapshot?: SelectionSnapshotCapture;
  }) {
    this.#stateRef = options.stateRef;
    this.#dom = options.dom;
    this.#protocol = options.protocol;
    this.#currentSignal = options.currentSignal;
    this.#revise = options.revise;
    this.#mutate = options.mutate;
    this.#announce = options.announce;
    this.#captureSnapshot = options.captureSnapshot ?? captureSelectionSnapshot;
  }

  /** Keep the pixels of a selection drawn here, for the kernel to receive with its note. */
  draw(selection: Selection, output: HTMLElement, detailElement: Element): SelectionCaptureJob {
    this.#drawings.set(selection.id, {
      output,
      detailElement,
      label: selection.label,
      image: null,
    });
    return this.reserve(selection.id);
  }

  /** The image of a drawing, or null while its capture runs. */
  drawnImage(selectionId: string): CaptureResult | null {
    return this.#drawings.get(selectionId)?.image ?? null;
  }

  /**
   * Let go of the drawing the kernel now holds as `saved`. Return where to
   * capture it again when the kernel gave it another label than its image shows.
   */
  release(saved: Selection): Pick<Drawing, "output" | "detailElement"> | null {
    const drawing = this.#drawings.get(saved.id);
    this.#drawings.delete(saved.id);
    return drawing && drawing.label !== saved.label ? drawing : null;
  }

  reserve(selectionId: string): SelectionCaptureJob {
    this.invalidate(selectionId);
    const job = {
      ticket: Symbol(selectionId),
      controller: new this.#dom.window.AbortController(),
      started: false,
    };
    this.#jobs.set(selectionId, job);
    return job;
  }

  #isActive(selectionId: string, job: SelectionCaptureJob): boolean {
    return this.#jobs.get(selectionId)?.ticket === job.ticket;
  }

  invalidate(selectionId: string): void {
    const job = this.#jobs.get(selectionId);
    if (!job) {
      return;
    }
    job.controller.abort();
    this.#jobs.delete(selectionId);
  }

  /** Drop the captures and drawings of selections that are neither open nor drawn. */
  reconcile(selectionIds: ReadonlySet<string>): void {
    for (const [selectionId, job] of this.#jobs) {
      if (job.started && !selectionIds.has(selectionId)) {
        this.invalidate(selectionId);
      }
    }
    for (const selectionId of this.#drawings.keys()) {
      if (!selectionIds.has(selectionId)) {
        this.#drawings.delete(selectionId);
        this.invalidate(selectionId);
      }
    }
  }

  /** Record a failed image for a selection whose capture cannot complete. */
  settleUnavailable(selectionId: string, error = TARGET_CHANGED): void {
    const drawing = this.#drawings.get(selectionId);
    if (drawing?.image) {
      return;
    }
    this.invalidate(selectionId);
    if (drawing) {
      drawing.image = { status: "failed", snapshot: this.#failedSnapshot(error) };
    }
    if (this.#currentSignal().aborted) {
      return;
    }
    this.#mutate({
      run: (state) => {
        const current = state.selections.find((selection) => selection.id === selectionId);
        if (!current || current.snapshot.status !== "pending") {
          return Promise.resolve({ revision: state.revision });
        }
        return this.#protocol.putSelection(
          { ...current, snapshot: this.#failedSnapshot(error) },
          "clear",
          state.revision,
        );
      },
      until: (latest) => {
        const current = latest.selections.find((selection) => selection.id === selectionId);
        return !current || current.snapshot.status !== "pending";
      },
      failed: "Snapshot capture could not be settled",
      onFailure: this.#announce,
    });
  }

  async capture(
    selection: Selection,
    output: HTMLElement,
    detailElement: Element,
    job: SelectionCaptureJob,
  ): Promise<void> {
    const signal = job.controller.signal;
    try {
      signal.throwIfAborted();
      if (this.#drawings.has(selection.id)) {
        // The note editor opens before the capture takes the main thread.
        await this.#dom.afterNextPaint(signal);
      } else {
        const current = this.#stateRef.current.selections.find(({ id }) => id === selection.id);
        if (!current || !sameAnchor(current.anchor, selection.anchor)) {
          return;
        }
      }
      if (!this.#isActive(selection.id, job)) {
        return;
      }
      job.started = true;
      const result = await this.#captureSnapshot({
        selectionId: selection.id,
        marker: { label: selection.label, color: markHex(selection.author.color) },
        anchor: this.#capturedAnchor(selection, output),
        output,
        detailElement,
        context: this.#captureContext(selection, output),
        signal,
      });
      signal.throwIfAborted();
      // An agent names a place in fractions of the output it saw. Its mark
      // settles, with its image, on the chart, row, or card under it, so it
      // stays there when the output reflows or reorders, and names that
      // element, so the agent can read what it marked.
      const placement = isAgentMark(selection)
        ? agentPlacement(selection, output)
        : {
            anchor: selection.anchor,
            domHint: selection.domHint,
            output: selection.output,
            part: selection.part,
          };
      await this.#commit(selection, placement, output, job, result);
    } catch (error) {
      if (!this.#isActive(selection.id, job)) {
        return;
      }
      if (!signal.aborted && !isAbortCause(error)) {
        this.settleUnavailable(selection.id, "Snapshot capture did not complete.");
      }
      throw error;
    } finally {
      if (this.#isActive(selection.id, job)) {
        this.#jobs.delete(selection.id);
      }
    }
  }

  /**
   * A DOM target captures in its declared context, and an element an agent
   * marked by its text within its whole output, so the image shows where the
   * element sits.
   */
  #captureContext(selection: Selection, output: HTMLElement): HTMLElement | "auto" | undefined {
    const { target } = selection;
    if (target.kind === "dom") {
      return this.#dom.captureContext(output);
    }
    if (target.kind === "code" || target.text === undefined) {
      return undefined;
    }
    return this.#dom.getOutputCell(target.cellIds[0])?.element;
  }

  /** The region the image annotates: a code selection's lines where they are now. */
  #capturedAnchor(selection: Selection, output: HTMLElement): Selection["anchor"] {
    if (selection.target.kind === "code") {
      return this.#dom.getTarget(selection.target)?.region ?? selection.anchor;
    }
    return currentAnchor(output, selection.anchor);
  }

  dispose(): void {
    for (const job of this.#jobs.values()) {
      job.controller.abort();
    }
    this.#jobs.clear();
    this.#drawings.clear();
  }

  async #commit(
    selection: Selection,
    placement: Placement,
    output: HTMLElement,
    job: SelectionCaptureJob,
    result: CaptureResult,
  ): Promise<void> {
    const lifecycleSignal = this.#currentSignal();
    const captureSignal = job.controller.signal;
    if (captureSignal.aborted || !this.#isActive(selection.id, job)) {
      return;
    }
    let skipped = false;
    let retainedOutdated = false;
    let committedStatus = result.status;
    let committedSnapshot: Selection["snapshot"] | null = null;
    await this.#revise({
      run: async (state) => {
        const current = state.selections.find((candidate) => candidate.id === selection.id);
        skipped = captureSignal.aborted || !this.#isActive(selection.id, job);
        const drawing = current ? undefined : this.#drawings.get(selection.id);
        if (drawing && !skipped) {
          drawing.image = this.#isCanonicalTarget(selection, output)
            ? result
            : { status: "failed", snapshot: this.#failedSnapshot() };
        }
        // Another view may already have settled an agent's mark, whose
        // first image stays.
        skipped ||=
          current !== undefined &&
          isAgentMark(current) &&
          current.snapshot.status !== "pending" &&
          current.snapshot.status !== "failed";
        if (
          skipped ||
          !current ||
          !sameTarget(current, selection) ||
          !sameAnchor(current.anchor, selection.anchor)
        ) {
          return { revision: state.revision };
        }
        const currentResult: CaptureResult = this.#isCanonicalTarget(selection, output)
          ? result
          : { status: "failed", snapshot: this.#failedSnapshot() };
        committedStatus = currentResult.status;
        committedSnapshot =
          currentResult.status === "available"
            ? currentResult.snapshot.metadata
            : currentResult.snapshot;
        if (currentResult.status === "failed" && current.snapshot.status === "outdated") {
          retainedOutdated = true;
          return { revision: state.revision };
        }
        // A mark that already settled as unavailable keeps its first reason.
        if (currentResult.status === "failed" && current.snapshot.status === "failed") {
          skipped = true;
          return { revision: state.revision };
        }
        const imageAction: ImageAction = currentResult.status === "available" ? "replace" : "clear";
        return this.#protocol.putSelection(
          { ...current, ...placement, snapshot: committedSnapshot },
          imageAction,
          state.revision,
          currentResult.status === "available" ? currentResult.snapshot.bytes : undefined,
        );
      },
      until: (latest) => {
        const current = latest.selections.find((candidate) => candidate.id === selection.id);
        return (
          skipped ||
          !current ||
          !sameTarget(current, selection) ||
          (!sameAnchor(current.anchor, selection.anchor) &&
            !sameAnchor(current.anchor, placement.anchor)) ||
          (committedStatus === "failed" && current.snapshot.status === "outdated") ||
          (committedSnapshot !== null && sameSnapshot(current.snapshot, committedSnapshot))
        );
      },
      done: () => {
        const current = this.#stateRef.current.selections.find(
          (candidate) => candidate.id === selection.id,
        );
        if (
          skipped ||
          lifecycleSignal.aborted ||
          captureSignal.aborted ||
          !this.#isActive(selection.id, job) ||
          !current ||
          !sameAnchor(current.anchor, placement.anchor)
        ) {
          return;
        }
        this.#announce(
          committedStatus === "available"
            ? "Image ready."
            : retainedOutdated
              ? "Previous image retained. Move or reselect to capture a new observation."
              : "Image unavailable. Text context is ready.",
        );
      },
    });
  }

  #isCanonicalTarget(selection: Selection, output: HTMLElement): boolean {
    return output.isConnected && this.#dom.getTarget(selection.target)?.element === output;
  }

  #failedSnapshot(error = TARGET_CHANGED): Extract<Selection["snapshot"], { status: "failed" }> {
    return {
      status: "failed",
      capturedAt: new this.#dom.window.Date().toISOString(),
      error,
    };
  }
}

function sameTarget(left: Selection, right: Selection): boolean {
  return JSON.stringify(left.target) === JSON.stringify(right.target);
}

function sameSnapshot(left: Selection["snapshot"], right: Selection["snapshot"]): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

/** Where a mark sits in its output, and what it sits on. */
type Placement = Pick<Selection, "anchor" | "domHint" | "output" | "part">;

function agentPlacement(selection: Selection, output: HTMLElement): Placement {
  // A mark on text covers the element that shows it, which may hold no
  // element of its own.
  const under = elementUnder(output, anchorCenter(output, selection.anchor)) ?? output;
  const selected = selectedElement(under, output, selection.anchor);
  return {
    anchor: selection.anchor.frame
      ? selection.anchor
      : anchorOnFrameIn(selection.anchor, output, selected),
    domHint: selection.domHint ?? collectDomHint(selected, output),
    ...(selection.output === undefined && selection.part === undefined
      ? { output: undefined, part: undefined, ...partIdentity(selected, output) }
      : { output: selection.output, part: selection.part }),
  };
}
