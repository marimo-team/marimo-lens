import type {
  AttentionEvent,
  ClientCommand,
  CommandPayload,
  CommandType,
  ImageAction,
  LensResponse,
  RelatedRequests,
  Selection,
  TransportEnvelope,
  TransportValue,
} from "@marimo-lens/protocol";

import {
  ClientCommandSchema,
  ImageResponsePayloadSchema,
  RelatedResponsePayloadSchema,
  WIDGET_TRANSPORT_VERSION,
  parseContract,
  parseAttentionEvent,
  parseLensResponse,
  parseTransportEnvelope,
} from "@marimo-lens/protocol";

import type { LensProtocol } from "@/anywidget/lens-protocol";
import type {
  LensWidgetModel,
  OutputCaptureHandler,
  OutputCaptureView,
} from "@/anywidget/transport";

import { LensProtocolError } from "@/anywidget/error";
import { exactBytes, OutputCaptureTransport } from "@/anywidget/output-capture-transport";

export { LensProtocolError };

/** How long a read waits. A change has no deadline, since a busy kernel still applies it. */
const READ_TIMEOUT_MS = 20_000;
/** How long a change goes unanswered before the view says it waits. */
const WAITING_AFTER_MS = 2000;

type Reply = { response: LensResponse; buffers: Array<DataView> };

type PendingRequest = {
  command: ClientCommand;
  resolve: (reply: Reply) => void;
  reject: (error: Error) => void;
  timer: number;
};

export class LensProtocolClient implements LensProtocol {
  readonly #model: LensWidgetModel;
  readonly #window: Window;
  readonly #pending = new Map<string, PendingRequest>();
  readonly #attentionListeners = new Set<(event: AttentionEvent) => void>();
  readonly #captures: OutputCaptureTransport;
  /** The changes the kernel has left unanswered for a while. */
  readonly #unanswered = new Set<string>();
  readonly #waitingListeners = new Set<() => void>();
  #started = false;

  constructor(model: LensWidgetModel, ownerWindow: Window) {
    this.#model = model;
    this.#window = ownerWindow;
    this.#captures = new OutputCaptureTransport(model, ownerWindow);
  }

  start(): void {
    if (this.#started) {
      return;
    }
    this.#model.on("msg:custom", this.#handleMessage);
    this.#started = true;
    this.#captures.connect();
  }

  dispose(): void {
    this.#captures.disconnect();
    if (this.#started) {
      this.#model.off("msg:custom", this.#handleMessage);
    }
    this.#started = false;
    for (const requestId of this.#pending.keys()) {
      this.#take(requestId)?.reject(
        new LensProtocolError("client_disposed", "Lens closed before the request completed"),
      );
    }
    this.#attentionListeners.clear();
  }

  readonly waiting = {
    subscribe: (listener: () => void): (() => void) => {
      this.#waitingListeners.add(listener);
      return () => this.#waitingListeners.delete(listener);
    },
    get: (): boolean => this.#unanswered.size > 0,
  };

  onAttention(listener: (event: AttentionEvent) => void): () => void {
    this.#attentionListeners.add(listener);
    return () => this.#attentionListeners.delete(listener);
  }

  onOutputCapture(view: OutputCaptureView, handler: OutputCaptureHandler): () => void {
    return this.#captures.register(view, handler);
  }

  putSelection(
    selection: Selection,
    imageAction: ImageAction,
    expectedRevision: number,
    bytes?: Uint8Array,
  ): Promise<LensResponse> {
    return this.#mutate(
      "selection.put",
      { selection, imageAction, expectedRevision, commit: false },
      bytes ? [exactBytes(bytes).buffer] : [],
    );
  }

  createSelection(
    selection: Selection,
    expectedRevision: number,
    bytes?: Uint8Array,
  ): Promise<LensResponse> {
    return this.#mutate(
      "selection.put",
      { selection, imageAction: bytes ? "replace" : "clear", expectedRevision, commit: true },
      bytes ? [exactBytes(bytes).buffer] : [],
    );
  }

  saveNote(selection: Selection, expectedRevision: number): Promise<LensResponse> {
    return this.#mutate("selection.put", {
      selection,
      imageAction: "preserve",
      expectedRevision,
      commit: true,
    });
  }

  /** Send committed requests to `agentId` from now on, or let Lens pick with null. */
  chooseAgent(agentId: string | null): Promise<LensResponse> {
    return this.#mutate("agent.choose", { agentId });
  }

  activateSelection(selectionId: string, expectedRevision: number): Promise<LensResponse> {
    return this.#mutate("selection.activate", { selectionId, expectedRevision });
  }

  deleteSelection(selectionId: string, expectedRevision: number): Promise<LensResponse> {
    return this.#mutate("selection.delete", { selectionId, expectedRevision });
  }

  acknowledgeMark(selectionId: string, expectedRevision: number): Promise<LensResponse> {
    return this.#mutate("selection.acknowledge", { selectionId, expectedRevision });
  }

  reopenSelection(payload: CommandPayload<"selection.reopen">): Promise<LensResponse> {
    return this.#mutate("selection.reopen", payload);
  }

  /** Read the annotated PNG that the notebook's record keeps for a resolved selection. */
  async getImage(sha256: string): Promise<Uint8Array<ArrayBuffer>> {
    const { response, buffers } = await this.#send("image.get", { sha256 }, [], READ_TIMEOUT_MS);
    const payload = parseReply(() =>
      parseContract(ImageResponsePayloadSchema, response.payload, "Image response"),
    );
    if (payload.sha256 !== sha256) {
      throw new LensProtocolError(
        "invalid_response",
        "Image response must identify the requested image",
      );
    }
    return exactBytes(buffers[0]);
  }

  /** Read the earlier requests related to an open selection request, which no trait carries. */
  async getRelated(selectionId: string): Promise<RelatedRequests> {
    const { response } = await this.#send("related.get", { selectionId }, [], READ_TIMEOUT_MS);
    const { related } = parseReply(() =>
      parseContract(RelatedResponsePayloadSchema, response.payload, "Related requests response"),
    );
    if (related.selectionId !== selectionId) {
      throw new LensProtocolError(
        "invalid_response",
        "Related requests response must identify the requested selection",
      );
    }
    return related;
  }

  readRequest(opening: string): Promise<LensResponse> {
    return this.#mutate("request.read", { opening });
  }

  setStanding(payload: CommandPayload<"standing.set">): Promise<LensResponse> {
    return this.#mutate("standing.set", payload);
  }

  stopRecord(): Promise<LensResponse> {
    return this.#mutate("record.stop", {});
  }

  #mutate<TType extends CommandType>(
    type: TType,
    payload: CommandPayload<TType>,
    buffers: Array<ArrayBuffer> = [],
  ): Promise<LensResponse> {
    return this.#send(type, payload, buffers).then(({ response }) => response);
  }

  /**
   * Send one command and wait for its reply. A read gives up after
   * `deadline`. A change waits until the kernel answers or the host fails to
   * deliver it, since a deadline could not say whether it applies later.
   */
  #send<TType extends CommandType>(
    type: TType,
    payload: CommandPayload<TType>,
    buffers: Array<ArrayBuffer> = [],
    deadline?: number,
  ): Promise<Reply> {
    if (!this.#started) {
      return Promise.reject(
        new LensProtocolError("client_disposed", "Lens is not connected to its widget model"),
      );
    }
    const requestId = createRequestId(this.#window);
    let command: ClientCommand;
    try {
      command = parseContract(
        ClientCommandSchema,
        {
          protocol: "marimo-lens.command",
          version: WIDGET_TRANSPORT_VERSION,
          requestId,
          type,
          payload,
        },
        "Lens command",
      );
      validateOutgoingBuffers(command, buffers);
    } catch (error) {
      return Promise.reject(error instanceof Error ? error : new Error(String(error)));
    }

    return new Promise<Reply>((resolve, reject) => {
      const timer = this.#window.setTimeout(() => {
        if (deadline === undefined) {
          this.#unanswered.add(requestId);
          this.#publishWaiting();
          return;
        }
        this.#take(requestId)?.reject(
          new LensProtocolError("timeout", "The kernel did not respond. Try again."),
        );
      }, deadline ?? WAITING_AFTER_MS);
      this.#pending.set(requestId, { command, resolve, reject, timer });
      const undelivered = () =>
        this.#take(requestId)?.reject(
          new LensProtocolError("undelivered", "Lens could not reach the kernel. Try again."),
        );
      try {
        // marimo's model answers with a promise that rejects when the server
        // did not take the message. Other hosts return nothing.
        void Promise.resolve(this.#model.send(command, undefined, buffers)).catch(undelivered);
      } catch {
        undelivered();
      }
    }).then((reply) => {
      if (!reply.response.ok) {
        throw new LensProtocolError(
          reply.response.error.code,
          reply.response.error.message,
          reply.response.revision,
        );
      }
      return reply;
    });
  }

  readonly #handleMessage = (message: TransportValue, buffers: Array<DataView> = []): void => {
    const envelope = parseTransportEnvelope(message);
    if (!envelope) {
      return;
    }
    switch (envelope.protocol) {
      case "marimo-lens.command":
        this.#captures.accept(envelope, buffers);
        return;
      case "marimo-lens.event":
        if (!this.#captures.accept(envelope, buffers)) {
          this.#acceptEvent(envelope, buffers);
        }
        return;
      case "marimo-lens.response":
        this.#acceptResponse(envelope, buffers);
        return;
      default:
        return;
    }
  };

  #acceptEvent(message: TransportEnvelope, buffers: ReadonlyArray<DataView>): void {
    if (buffers.length !== 0) {
      return;
    }
    const event = tryParse(() => parseAttentionEvent(message));
    if (event) {
      dispatch(this.#attentionListeners, event);
    }
  }

  /** End the wait for `requestId` and return it, or undefined when it already ended. */
  #take(requestId: string): PendingRequest | undefined {
    const pending = this.#pending.get(requestId);
    if (!pending) {
      return undefined;
    }
    this.#window.clearTimeout(pending.timer);
    this.#pending.delete(requestId);
    if (this.#unanswered.delete(requestId)) {
      this.#publishWaiting();
    }
    return pending;
  }

  #publishWaiting(): void {
    for (const listener of this.#waitingListeners) {
      listener();
    }
  }

  #acceptResponse(message: TransportEnvelope, buffers: Array<DataView>): void {
    const pending = message.requestId === undefined ? undefined : this.#take(message.requestId);
    if (!pending) {
      return;
    }
    try {
      const response = parseLensResponse(message);
      validateReply(pending.command, response, buffers);
      pending.resolve({ response, buffers });
    } catch (error) {
      pending.reject(
        error instanceof LensProtocolError
          ? error
          : new LensProtocolError(
              "invalid_response",
              error instanceof Error ? error.message : String(error),
            ),
      );
    }
  }
}

function validateOutgoingBuffers(
  command: ClientCommand,
  buffers: ReadonlyArray<ArrayBuffer>,
): void {
  const expected =
    command.type === "selection.put" && command.payload.imageAction === "replace" ? 1 : 0;
  if (buffers.length === expected) {
    return;
  }
  throw new LensProtocolError(
    "invalid_command",
    expected === 1
      ? "Replacing a snapshot requires one PNG buffer"
      : `${command.type} cannot include a PNG buffer`,
  );
}

function validateReply(
  command: ClientCommand,
  response: LensResponse,
  buffers: ReadonlyArray<DataView>,
): void {
  const expected = response.ok && command.type === "image.get" ? 1 : 0;
  if (buffers.length !== expected) {
    throw new LensProtocolError(
      "invalid_response",
      `${command.type} response must contain ${expected === 0 ? "no buffers" : "one PNG buffer"}`,
    );
  }
  if (
    response.ok &&
    "expectedRevision" in command.payload &&
    response.revision !== command.payload.expectedRevision + 1 &&
    !(
      command.type === "selection.acknowledge" &&
      response.revision === command.payload.expectedRevision
    )
  ) {
    throw new LensProtocolError(
      "invalid_response",
      "Selection mutation response must advance the requested revision once",
      response.revision,
    );
  }
}

/** Parse a reply payload, reporting a contract failure as an invalid response. */
function parseReply<T>(parse: () => T): T {
  try {
    return parse();
  } catch (error) {
    throw new LensProtocolError(
      "invalid_response",
      error instanceof Error ? error.message : String(error),
    );
  }
}

function dispatch<T>(listeners: ReadonlySet<(event: T) => void>, event: T): void {
  const failures: Array<unknown> = [];
  for (const listener of listeners) {
    try {
      listener(event);
    } catch (error) {
      failures.push(error);
    }
  }
  if (failures.length > 0) {
    throw failures[0];
  }
}

function tryParse<T>(parse: () => T): T | null {
  try {
    return parse();
  } catch {
    return null;
  }
}

function createRequestId(ownerWindow: Window): string {
  const ownerGlobal = ownerWindow.self;
  return (
    ownerWindow.crypto.randomUUID?.() ??
    `request-${ownerGlobal.Date.now().toString(36)}-${ownerGlobal.Math.random()
      .toString(36)
      .slice(2, 10)}`
  );
}
