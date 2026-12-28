import type {
  Agents,
  AnsweredRequest,
  AttentionEvent,
  CellNames,
  CommandPayload,
  ImageAction,
  LensRequest,
  LensResponse,
  LensState,
  RecordKeeping,
  RelatedRequests,
  Selection,
  TargetSelector,
} from "@marimo-lens/protocol";

import { WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";

import type { LensProtocol } from "@/anywidget/lens-protocol";
import type { LensModel } from "@/anywidget/model";

import { LensProtocolError } from "@/anywidget/error";

/** The traits Python publishes, which a scenario sets and the page Lens changes. */
export type LensFields = {
  state: LensState;
  requests: Array<LensRequest>;
  record: RecordKeeping;
  cellNames: CellNames;
  agents: Agents;
  /** The Lens `dom_selector`. Omitted, as Python publishes null when `mount()` sets none. */
  selector?: TargetSelector;
};

/** How the next related-requests read answers: as Python does, slowly, or with a refusal. */
export type RelatedMode =
  | { kind: "answer"; history: RelatedRequests["history"] }
  | { kind: "slow"; ms: number }
  | { kind: "fail"; message: string };

/**
 * A Lens that lives in the page: it holds the traits a scenario sets and
 * answers the view's commands the way Python does, so the dock, sheet,
 * markers, and receipts run with no kernel.
 */
export class PageLens implements LensProtocol {
  #fields: LensFields;
  #css = "";
  readonly #images = new Map<string, Uint8Array<ArrayBuffer>>();
  #model: LensModel;
  readonly #listeners = new Set<() => void>();
  readonly #attention = new Set<(event: AttentionEvent) => void>();
  #related: RelatedMode = { kind: "answer", history: "complete" };
  #openings = 0;

  constructor(fields: LensFields) {
    this.#fields = fields;
    this.#model = this.#snapshot();
  }

  /** The model the view reads, a new object after each change. */
  model = (): LensModel => this.#model;

  subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  };

  /** Replace some traits, as Python publishes them. */
  set(update: Partial<LensFields>): void {
    this.#fields = { ...this.#fields, ...update };
    this.#changed();
  }

  get fields(): LensFields {
    return this.#fields;
  }

  /** The stylesheet the Lens root's shadow tree takes. */
  setCss(css: string): void {
    this.#css = css;
    this.#changed();
  }

  /** Send an agent's activity or reveal, as Python does. */
  attend(event: AttentionEvent): void {
    for (const listener of this.#attention) {
      listener(event);
    }
  }

  start(): void {}

  /** The page answers at once, so the view never waits. */
  readonly waiting = { subscribe: () => () => {}, get: () => false };

  dispose(): void {
    this.#attention.clear();
  }

  onAttention(listener: (event: AttentionEvent) => void): () => void {
    this.#attention.add(listener);
    return () => this.#attention.delete(listener);
  }

  onOutputCapture(): () => void {
    return () => {};
  }

  putSelection(
    selection: Selection,
    imageAction?: ImageAction,
    _expectedRevision?: number,
    bytes?: Uint8Array,
  ): Promise<LensResponse> {
    if (imageAction === "replace" && selection.snapshot.status === "available" && bytes) {
      this.#images.set(selection.snapshot.sha256, new Uint8Array(bytes));
    }
    const { state } = this.#fields;
    const others = state.selections.filter((stored) => stored.id !== selection.id);
    const kept = state.selections.find((stored) => stored.id === selection.id);
    // The opening is the kernel's, so a put keeps the one the request holds.
    const { opening: _sent, ...input } = selection;
    const next: Selection = kept
      ? { ...kept, ...input }
      : { ...input, comments: [], opening: this.opening(selection.id) };
    const number = Number(state.nextLabel.slice(1));
    return this.#commit({
      ...state,
      nextLabel: kept ? state.nextLabel : `S${number + 1}`,
      currentSelectionId: next.id,
      selections: [...others, next],
    });
  }

  /** Create the selection with its note and image, and send its request, as Python does. */
  createSelection(
    selection: Selection,
    expectedRevision: number,
    bytes?: Uint8Array,
  ): Promise<LensResponse> {
    this.#send(selection.id);
    return this.putSelection(selection, bytes ? "replace" : "clear", expectedRevision, bytes);
  }

  /** Save the note and send the request to the agent Lens sends to, as Python does. */
  saveNote(selection: Selection): Promise<LensResponse> {
    this.#send(selection.id);
    return this.putSelection(selection);
  }

  /** Send every request that waits or failed to the recipient, `committed` among them, as the outbox does. */
  #send(committed?: string): void {
    const { agents } = this.#fields;
    const waiting: Agents["deliveries"] =
      committed === undefined ? {} : { [committed]: { state: "waiting" } };
    const deliveries = { ...agents.deliveries, ...waiting };
    const recipient = agents.agents.find((agent) => agent.id === agents.recipient);
    const at = new Date().toISOString();
    this.#fields = {
      ...this.#fields,
      agents: {
        ...agents,
        deliveries: recipient
          ? Object.fromEntries(
              Object.entries(deliveries).map(([id, delivery]) => [
                id,
                delivery.state === "sent"
                  ? delivery
                  : { state: "sent" as const, agent: recipient.name, at },
              ]),
            )
          : deliveries,
      },
    };
  }

  chooseAgent(agentId: string | null): Promise<LensResponse> {
    const { agents } = this.#fields;
    const only = agents.agents.length === 1 ? (agents.agents[0]?.id ?? null) : null;
    const picked = agents.agents.some((agent) => agent.id === agentId) ? agentId : null;
    this.#fields = {
      ...this.#fields,
      agents: { ...agents, chosen: agentId, recipient: picked ?? only },
    };
    this.#send();
    this.#changed();
    return this.#respond();
  }

  /** A new ID for an opening of request `id`, as Python gives each opening one. */
  opening(id: string): string {
    this.#openings += 1;
    return `e-page-${id}-${this.#openings}`;
  }

  activateSelection(selectionId: string): Promise<LensResponse> {
    return this.#commit({ ...this.#fields.state, currentSelectionId: selectionId });
  }

  deleteSelection(selectionId: string): Promise<LensResponse> {
    const { state } = this.#fields;
    return this.#commit({
      ...state,
      currentSelectionId:
        state.currentSelectionId === selectionId ? null : state.currentSelectionId,
      selections: state.selections.filter((selection) => selection.id !== selectionId),
    });
  }

  acknowledgeMark(selectionId: string): Promise<LensResponse> {
    const { state } = this.#fields;
    return this.#commit({
      ...state,
      selections: state.selections.map((selection) =>
        selection.id === selectionId
          ? { ...selection, acknowledgedAt: new Date().toISOString() }
          : selection,
      ),
    });
  }

  reopenSelection({ opening }: CommandPayload<"selection.reopen">): Promise<LensResponse> {
    const { requests, state } = this.#fields;
    const request = requests.find((item) => item.opening === opening);
    if (!request?.selection || request.label === undefined) {
      return this.#respond();
    }
    this.#fields = { ...this.#fields, requests: requests.filter((item) => item !== request) };
    const reopened: Selection = {
      id: request.id,
      label: request.label,
      note: request.note,
      ...request.selection,
      createdAt: new Date().toISOString(),
      snapshot: { status: "pending" },
      author: { kind: "person", name: "Péter", color: "blue" },
      comments: [],
      opening: this.opening(request.id),
    };
    if (request.state !== "open") {
      reopened.previousResolution = { opening, summary: request.summary };
    }
    return this.#commit({
      ...state,
      currentSelectionId: request.id,
      selections: [...state.selections, reopened],
    });
  }

  async getImage(sha256: string): Promise<Uint8Array<ArrayBuffer>> {
    const captured = this.#images.get(sha256);
    if (captured) {
      return captured;
    }
    const canvas = document.createElement("canvas");
    canvas.width = 480;
    canvas.height = 280;
    const context = canvas.getContext("2d");
    if (!context) {
      throw new Error("Cannot draw the annotated image on this canvas");
    }
    context.fillStyle = "#f4f7fb";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.strokeStyle = "#0880ea";
    context.lineWidth = 3;
    context.strokeRect(120, 60, 200, 140);
    context.fillStyle = "#1f2933";
    context.font = "16px sans-serif";
    context.fillText(`Annotated image ${sha256.slice(0, 8)}`, 16, 28);
    const blob = await new Promise<Blob | null>((resolve) => {
      canvas.toBlob(resolve);
    });
    if (!blob) {
      throw new Error("Canvas could not encode the annotated image as PNG");
    }
    return new Uint8Array(await blob.arrayBuffer());
  }

  /** Answer the following related-requests reads as `mode` says. */
  relatedAs(mode: RelatedMode): void {
    this.#related = mode;
  }

  /**
   * Read the related requests of an open selection request as Python does
   * for a selection with no part identities: the resolved requests on its
   * producing cell, newest first.
   */
  async getRelated(selectionId: string): Promise<RelatedRequests> {
    const mode = this.#related;
    if (mode.kind === "slow") {
      await new Promise((resolve) => {
        window.setTimeout(resolve, mode.ms);
      });
    }
    const selection = this.#fields.state.selections.find(
      (open) => open.id === selectionId && open.author.kind === "person",
    );
    if (!selection) {
      throw new LensProtocolError(
        "selection_not_found",
        "Lens has no open selection request with this ID.",
      );
    }
    if (mode.kind === "fail") {
      throw new LensProtocolError("runtime_unavailable", mode.message);
    }
    const cells = new Set(selection.target.cellIds);
    return {
      selectionId,
      history: mode.kind === "answer" ? mode.history : "complete",
      requests: this.#fields.requests
        .filter((request) => request.state !== "open")
        .filter((request) => request.selection?.target.cellIds.some((cellId) => cells.has(cellId)))
        .toReversed()
        .map((request) => ({
          id: request.id,
          label: request.label ?? null,
          note: request.note,
          asker: "Ana",
          resolvedAt: request.resolvedAt,
        })),
      omitted: 0,
    };
  }

  readRequest(opening: string): Promise<LensResponse> {
    return this.#settle(
      (request) => request.opening === opening,
      () => ({}),
    );
  }

  setStanding({
    requestId,
    opening,
    standing,
  }: CommandPayload<"standing.set">): Promise<LensResponse> {
    const reply = this.#fields.requests.find((request) => request.id === requestId);
    if (!reply || reply.state === "open" || reply.opening !== opening) {
      return Promise.reject(
        new LensProtocolError(
          "resolution_not_found",
          "The reply changed. Read the latest reply before answering.",
        ),
      );
    }
    return this.#settle(
      (request) => request === reply,
      (at) => ({
        question: undefined,
        standing: standing === null ? undefined : { value: standing, by: "Péter", at },
      }),
    );
  }

  /** Read the reply of the request `matches` names, and change what `said` returns, as Python does. */
  #settle(
    matches: (request: LensRequest) => boolean,
    said: (at: string) => Pick<AnsweredRequest, "question" | "standing"> | Record<string, never>,
  ): Promise<LensResponse> {
    const at = new Date().toISOString();
    this.set({
      requests: this.#fields.requests.map((request) =>
        matches(request) && request.state !== "open"
          ? {
              ...request,
              state: "read",
              readAt: request.state === "read" ? request.readAt : at,
              ...said(at),
            }
          : request,
      ),
    });
    return this.#respond();
  }

  stopRecord(): Promise<LensResponse> {
    this.set({ record: { keeps: "session" } });
    return this.#respond();
  }

  #commit(state: LensState): Promise<LensResponse> {
    this.#fields = { ...this.#fields, state: { ...state, revision: state.revision + 1 } };
    this.#changed();
    return this.#respond();
  }

  #respond(): Promise<LensResponse> {
    return Promise.resolve({
      protocol: "marimo-lens.response",
      version: WIDGET_TRANSPORT_VERSION,
      requestId: crypto.randomUUID(),
      revision: this.#fields.state.revision,
      payload: {},
      ok: true,
    });
  }

  #changed(): void {
    this.#model = this.#snapshot();
    for (const listener of this.#listeners) {
      listener();
    }
  }

  #snapshot(): LensModel {
    return {
      ...this.#fields,
      css: this.#css,
      protocol: this,
      selector: this.#fields.selector ?? null,
    };
  }
}
