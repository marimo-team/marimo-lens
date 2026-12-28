import type {
  CaptureViewIdentity,
  ClientCommand,
  LensResponse,
  LensState,
  OutputCaptureCommand,
  OutputCaptureImage,
  TransportValue,
  OutputCaptureReadinessEvent,
} from "@marimo-lens/protocol";

type WidgetOutboundMessage = ClientCommand | LensResponse | OutputCaptureReadinessEvent;
type WidgetMessageHandler = (message: TransportValue, buffers: Array<DataView>) => void;

export type LensWidgetModel = {
  get(key: "_state"): LensState;
  on(eventName: "msg:custom", handler: WidgetMessageHandler): void;
  off(eventName: "msg:custom", handler: WidgetMessageHandler): void;
  /** Hand a message to the host, which may answer with a promise that rejects when delivery fails. */
  send(
    message: WidgetOutboundMessage,
    callbacks?: undefined,
    buffers?: Array<ArrayBuffer> | Array<ArrayBufferView>,
  ): void | Promise<void>;
};

export type OutputCaptureAsset = Readonly<{
  image: OutputCaptureImage;
  bytes: Uint8Array;
}>;

export type OutputCaptureHandler = (
  command: OutputCaptureCommand,
  signal: AbortSignal,
) => Promise<OutputCaptureAsset>;

/**
 * Reads the document a capturing view renders in now and the keys its host
 * gave it, which the kernel matches to choose the one view that captures.
 */
export type OutputCaptureView = () => Omit<CaptureViewIdentity, "viewId">;
