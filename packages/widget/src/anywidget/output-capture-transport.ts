import type {
  OutputCaptureCommand,
  OutputCaptureFailurePayload,
  OutputCaptureResponsePayload,
  TransportEnvelope,
} from "@marimo-lens/protocol";

import {
  WIDGET_TRANSPORT_VERSION,
  boundedUtf16,
  hasTextContent,
  OutputCaptureAnnounceEventSchema,
  OutputCaptureImageSchema,
  parseContract,
  parseLensState,
  parseOutputCaptureCommand,
} from "@marimo-lens/protocol";
import { is } from "valibot";

import type {
  LensWidgetModel,
  OutputCaptureAsset,
  OutputCaptureHandler,
  OutputCaptureView,
} from "@/anywidget/transport";

import { LensProtocolError } from "@/anywidget/error";

const CAPTURE_TIMEOUT_MS = 15_000;

type ActiveCapture = {
  command: OutputCaptureCommand;
  controller: AbortController;
  timeout: number;
};

type Registration = { view: OutputCaptureView; handler: OutputCaptureHandler };

/**
 * One live view's side of output capture. The view announces its document and
 * keys while a handler is registered and its page shows, and runs only the
 * captures the kernel addressed to its `viewId`.
 *
 * A reload or a closed tab unloads the page without unmounting the view, and
 * the kernel outlives it. The view withdraws on `pagehide`, and announces again
 * when the back-forward cache restores the page. A host can lose the message a
 * closing page sends, so the view also announces itself when the kernel asks,
 * and a page that is gone stays silent.
 */
export class OutputCaptureTransport {
  readonly #model: LensWidgetModel;
  readonly #window: Window;
  readonly #viewId: string;
  #active: ActiveCapture | null = null;
  #registration: Registration | null = null;
  #captureReady = false;
  #connected = false;
  #hidden = false;

  constructor(model: LensWidgetModel, ownerWindow: Window) {
    this.#model = model;
    this.#window = ownerWindow;
    this.#viewId = ownerWindow.crypto.getRandomValues(new Uint32Array(4)).join("-");
  }

  connect(): void {
    if (this.#connected) {
      return;
    }
    this.#connected = true;
    this.#window.addEventListener("pagehide", this.#pageHidden);
    this.#window.addEventListener("pageshow", this.#pageShown);
    if (this.#registration) {
      this.#publishReadiness(true);
    }
  }

  disconnect(): void {
    this.#window.removeEventListener("pagehide", this.#pageHidden);
    this.#window.removeEventListener("pageshow", this.#pageShown);
    this.#abortActive("Lens output capture disconnected");
    this.#publishReadiness(false);
    this.#connected = false;
    this.#hidden = false;
    this.#registration = null;
  }

  readonly #pageHidden = (): void => {
    if (!this.#connected || this.#hidden) {
      return;
    }
    this.#hidden = true;
    this.#abortActive("The page showing Lens closed");
    this.#publishReadiness(false);
  };

  readonly #pageShown = (): void => {
    if (!this.#connected || !this.#hidden) {
      return;
    }
    this.#hidden = false;
    if (this.#registration) {
      this.#publishReadiness(true);
    }
  };

  register(view: OutputCaptureView, handler: OutputCaptureHandler): () => void {
    if (this.#registration) {
      throw new LensProtocolError(
        "capture_handler_conflict",
        "Lens already has an active output capture handler",
      );
    }
    const registration: Registration = { view, handler };
    this.#registration = registration;
    this.#publishReadiness(true);
    return () => {
      if (this.#registration !== registration) {
        return;
      }
      this.#registration = null;
      this.#abortActive("Lens output capture view was released");
      this.#publishReadiness(false);
    };
  }

  accept(message: TransportEnvelope, buffers: ReadonlyArray<DataView> = []): boolean {
    if (is(OutputCaptureAnnounceEventSchema, message)) {
      if (this.#captureReady) {
        this.#sendReadiness(true);
      }
      return true;
    }
    if (message.protocol !== "marimo-lens.command") {
      return false;
    }
    let command: OutputCaptureCommand;
    try {
      command = parseOutputCaptureCommand(message);
    } catch {
      return true;
    }
    // Another view captures a command addressed to it, so this view neither
    // rasterizes nor replies.
    if (!this.#captureReady || command.payload.viewId !== this.#viewId) {
      return true;
    }
    if (buffers.length !== 0) {
      this.#replyFailure(
        command,
        "invalid_command",
        "Output capture commands cannot include binary buffers",
      );
      return true;
    }
    void this.#capture(command);
    return true;
  }

  async #capture(command: OutputCaptureCommand): Promise<void> {
    const handler = this.#registration?.handler;
    if (!handler) {
      return;
    }
    this.#abortActive("Output capture was superseded by a newer request");

    const controller = new AbortController();
    const active: ActiveCapture = {
      command,
      controller,
      timeout: this.#window.setTimeout(() => {
        controller.abort(
          new LensProtocolError(
            "capture_timeout",
            "Output capture did not finish within 15 seconds",
          ),
        );
      }, CAPTURE_TIMEOUT_MS),
    };
    this.#active = active;

    try {
      const asset = await abortable(handler(command, controller.signal), controller.signal);
      if (this.#active !== active) {
        return;
      }
      this.#replySuccess(command, validateAsset(command, asset));
    } catch (error) {
      if (this.#active !== active) {
        return;
      }
      const cause = error instanceof Error ? error : new Error(String(error));
      const failure = captureFailure(cause, controller.signal);
      this.#replyFailure(command, failure.code, failure.message);
    } finally {
      this.#window.clearTimeout(active.timeout);
      if (this.#active === active) {
        this.#active = null;
      }
    }
  }

  #replySuccess(command: OutputCaptureCommand, asset: OutputCaptureAsset): void {
    void this.#model.send(
      {
        protocol: "marimo-lens.response",
        version: WIDGET_TRANSPORT_VERSION,
        requestId: command.requestId,
        ok: true,
        revision: this.#currentRevision(),
        payload: {
          viewId: this.#viewId,
          outputCellId: command.payload.outputCellId,
          image: asset.image,
        } satisfies OutputCaptureResponsePayload,
      },
      undefined,
      [exactBytes(asset.bytes).buffer],
    );
  }

  #replyFailure(command: OutputCaptureCommand, code: string, message: string): void {
    const errorCode = boundedUtf16(code, 128);
    const errorMessage = boundedUtf16(message, 500);
    void this.#model.send(
      {
        protocol: "marimo-lens.response",
        version: WIDGET_TRANSPORT_VERSION,
        requestId: command.requestId,
        ok: false,
        revision: this.#currentRevision(),
        payload: {
          viewId: this.#viewId,
          outputCellId: command.payload.outputCellId,
        } satisfies OutputCaptureFailurePayload,
        error: {
          code: hasTextContent(errorCode) ? errorCode : "capture_failed",
          message: hasTextContent(errorMessage) ? errorMessage : "Output capture failed",
        },
      },
      undefined,
      [],
    );
  }

  #abortActive(message: string): void {
    const active = this.#active;
    if (!active) {
      return;
    }
    this.#active = null;
    this.#window.clearTimeout(active.timeout);
    active.controller.abort(new LensProtocolError("capture_failed", message));
  }

  #currentRevision(): number {
    return parseLensState(this.#model.get("_state")).revision;
  }

  #publishReadiness(ready: boolean): void {
    if (this.#connected && this.#captureReady !== ready && !(ready && this.#hidden)) {
      this.#sendReadiness(ready);
    }
  }

  #sendReadiness(ready: boolean): void {
    const registration = this.#registration;
    try {
      void this.#model.send(
        ready && registration
          ? {
              protocol: "marimo-lens.event",
              version: WIDGET_TRANSPORT_VERSION,
              type: "output.capture.ready",
              payload: { ...registration.view(), viewId: this.#viewId },
            }
          : {
              protocol: "marimo-lens.event",
              version: WIDGET_TRANSPORT_VERSION,
              type: "output.capture.unready",
              payload: { viewId: this.#viewId },
            },
        undefined,
        [],
      );
      this.#captureReady = ready;
    } catch {
      if (!ready) {
        this.#captureReady = false;
      }
    }
  }
}

function validateAsset(
  command: OutputCaptureCommand,
  asset: OutputCaptureAsset,
): OutputCaptureAsset {
  const image = parseContract(OutputCaptureImageSchema, asset.image, "Output capture image");
  if (image.id !== `image:${command.requestId}` || asset.bytes.byteLength === 0) {
    throw new LensProtocolError("capture_failed", "Output capture returned invalid image data");
  }
  return { image, bytes: asset.bytes };
}

type CaptureFailure = {
  code: string;
  message: string;
};

function captureFailure(error: Error, signal: AbortSignal): CaptureFailure {
  const abortReason = signal.reason instanceof Error ? signal.reason : error;
  const value = signal.aborted ? abortReason : error;
  if (value instanceof LensProtocolError) {
    return { code: value.code, message: value.message };
  }
  return {
    code: "capture_failed",
    message: value.message,
  };
}

function abortable<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  if (signal.aborted) {
    return Promise.reject(signal.reason);
  }
  return new Promise((resolve, reject) => {
    const abort = () => reject(signal.reason);
    signal.addEventListener("abort", abort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener("abort", abort);
        resolve(value);
      },
      (error: unknown) => {
        signal.removeEventListener("abort", abort);
        reject(error);
      },
    );
  });
}

/** Copy `view` into a buffer of its own, as model messages send whole buffers. */
export function exactBytes(view: ArrayBufferView): Uint8Array<ArrayBuffer> {
  const copy = new Uint8Array(view.byteLength);
  copy.set(new Uint8Array(view.buffer, view.byteOffset, view.byteLength));
  return copy;
}
