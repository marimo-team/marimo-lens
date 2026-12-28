import type {
  AttentionEvent,
  CommandPayload,
  ImageAction,
  LensResponse,
  RelatedRequests,
  Selection,
} from "@marimo-lens/protocol";

import type { OutputCaptureHandler, OutputCaptureView } from "@/anywidget/transport";

/**
 * What a Lens view asks of its Lens and hears back from it.
 *
 * `LensProtocolClient` carries it over the AnyWidget comm, and the
 * playground answers it in the page. A mutation resolves with the Lens's
 * response once Python committed it, however long the kernel is busy, or
 * rejects with a `LensProtocolError`. The state it changes arrives through
 * the model's traits, not the response.
 * `start()` begins listening and `dispose()` rejects what is still pending.
 */
export interface LensProtocol {
  start(): void;
  dispose(): void;
  /** Whether the kernel has left a change unanswered for a while, as while it runs a cell. */
  readonly waiting: {
    readonly subscribe: (listener: () => void) => () => void;
    readonly get: () => boolean;
  };
  /** Listen for activity and reveal from agents. Returns the unsubscribe. */
  onAttention(listener: (event: AttentionEvent) => void): () => void;
  /** Answer the output captures agents address to this view. Returns the unregister. */
  onOutputCapture(view: OutputCaptureView, handler: OutputCaptureHandler): () => void;
  putSelection(
    selection: Selection,
    imageAction: ImageAction,
    expectedRevision: number,
    bytes?: Uint8Array,
  ): Promise<LensResponse>;
  /** Create a selection with its note and image, which commits its request and sends it to an agent. */
  createSelection(
    selection: Selection,
    expectedRevision: number,
    bytes?: Uint8Array,
  ): Promise<LensResponse>;
  /** Save a selection's note, which commits its request and sends it to an agent. */
  saveNote(selection: Selection, expectedRevision: number): Promise<LensResponse>;
  /** Send committed requests to `agentId` from now on, or let Lens pick with null. */
  chooseAgent(agentId: string | null): Promise<LensResponse>;
  activateSelection(selectionId: string, expectedRevision: number): Promise<LensResponse>;
  deleteSelection(selectionId: string, expectedRevision: number): Promise<LensResponse>;
  acknowledgeMark(selectionId: string, expectedRevision: number): Promise<LensResponse>;
  reopenSelection(payload: CommandPayload<"selection.reopen">): Promise<LensResponse>;
  /** Read an annotated PNG by its SHA-256 digest. */
  getImage(sha256: string): Promise<Uint8Array<ArrayBuffer>>;
  /** Read the earlier requests related to an open selection request. */
  getRelated(selectionId: string): Promise<RelatedRequests>;
  /** Mark the reply that closed `opening` read. */
  readRequest(opening: string): Promise<LensResponse>;
  /** Answer a request's question, or leave it without a standing for now with null. */
  setStanding(payload: CommandPayload<"standing.set">): Promise<LensResponse>;
  /** Write nothing more to disk until the kernel restarts. */
  stopRecord(): Promise<LensResponse>;
}
