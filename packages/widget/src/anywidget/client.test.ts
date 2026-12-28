import type { AnyModel } from "@anywidget/types";
import type {
  AttentionEvent,
  ClientCommand,
  LensResponse,
  OutputCaptureCommand,
  OutputCaptureReadinessEvent,
  TransportValue,
} from "@marimo-lens/protocol";

import { WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import type {
  OutputCaptureAsset,
  OutputCaptureHandler,
  OutputCaptureView,
} from "@/anywidget/transport";

import { LensProtocolClient, LensProtocolError } from "@/anywidget/client";
import { selectionFixture } from "@/testing/fixtures";

type ModelMessage =
  | ClientCommand
  | OutputCaptureCommand
  | LensResponse
  | AttentionEvent
  | OutputCaptureReadinessEvent;
type MessageHandler = Parameters<AnyModel["on"]>[1];
type SentMessage = { message: ModelMessage; buffers: Array<ArrayBuffer> };

const models: Array<FakeModel> = [];

const VIEW: OutputCaptureView = () => ({
  documentId: "document:notebook",
  documentPath: "/",
});

class FakeModel {
  handlers = new Set<MessageHandler>();
  sent: Array<SentMessage> = [];
  readiness: Array<OutputCaptureReadinessEvent> = [];
  onCommand?: (command: ClientCommand) => void;
  state = {
    revision: 7,
    nextLabel: "S1",
    currentSelectionId: null,
    selections: [],
  };
  readonly model: AnyModel = {
    get: (attribute) => (attribute === "_state" ? this.state : undefined),
    set: () => undefined,
    on: (eventName, handler) => {
      if (eventName === "msg:custom") {
        this.handlers.add(handler);
      }
    },
    off: (eventName, handler) => {
      if (eventName === "msg:custom" && handler) {
        this.handlers.delete(handler);
      }
    },
    save_changes: () => undefined,
    send: (message, _callbacks, buffers = []) => {
      this.record(message, Array.from(buffers, copyArrayBuffer));
    },
    widget_manager: {
      get_model: () => Promise.reject(new Error("Nested models are unavailable in this fixture")),
    },
  };

  constructor() {
    models.push(this);
  }

  /** The live view this model's capture handler announced. */
  get viewId(): string {
    const ready = this.readiness.find((event) => event.type === "output.capture.ready");
    if (!ready) {
      throw new Error("Expected a ready capture view");
    }
    return ready.payload.viewId;
  }

  emit(message: TransportValue | ModelMessage, buffers: Array<DataView> = []): void {
    for (const handler of this.handlers) {
      handler(message, buffers);
    }
  }

  asAnyModel(): AnyModel {
    return this.model;
  }

  private record(message: ModelMessage, buffers: Array<ArrayBuffer>): void {
    if (isReadinessEvent(message)) {
      this.readiness.push(message);
      return;
    }
    this.sent.push({ message, buffers });
    if (isClientCommand(message)) {
      this.onCommand?.(message);
    }
  }
}

afterEach(() => {
  models.length = 0;
  vi.useRealTimers();
});

describe("Lens protocol client", () => {
  test("uses one model listener for requests, events, and output capture", () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);

    client.start();
    client.start();
    client.onAttention(() => undefined);
    client.onOutputCapture(VIEW, async () => outputCaptureAsset("unused"));

    expect(model.handlers).toHaveLength(1);
    client.dispose();
    expect(model.handlers).toHaveLength(0);
  });

  test("ignores malformed and unrelated custom messages", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();

    const request = client.deleteSelection("selection-1", 7);
    const command = model.sent[0]?.message;
    if (!command || !isClientCommand(command)) {
      throw new Error("Expected pending Lens command");
    }

    expect(() => model.emit(null)).not.toThrow();
    expect(() => model.emit(undefined)).not.toThrow();
    expect(() => model.emit("kernel.status")).not.toThrow();
    expect(() => model.emit({ method: "update", state: { busy: false } })).not.toThrow();

    model.emit(success(command));
    await expect(request).resolves.toMatchObject({ revision: 8 });
    client.dispose();
  });

  test("announces output capture readiness for the handler lifetime", () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();

    const release = client.onOutputCapture(VIEW, async () => outputCaptureAsset("unused"));
    const viewId = model.viewId;
    expect(model.readiness).toEqual([
      {
        protocol: "marimo-lens.event",
        version: WIDGET_TRANSPORT_VERSION,
        type: "output.capture.ready",
        payload: { ...VIEW(), viewId },
      },
    ]);

    release();
    expect(model.readiness.at(-1)).toEqual(unreadyEvent(viewId));
    client.dispose();
  });

  test("announces its view as it is now each time the kernel asks", () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    let documentPath = "/sales";
    client.start();
    const release = client.onOutputCapture(
      () => ({ documentId: "document:page", documentPath }),
      async () => outputCaptureAsset("unused"),
    );
    const { viewId } = model;
    const announce = {
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "output.capture.announce",
    };

    documentPath = "/costs";
    model.emit(announce);
    release();
    model.emit(announce);

    expect(model.readiness.map(({ type, payload }) => ({ type, payload }))).toEqual([
      {
        type: "output.capture.ready",
        payload: { viewId, documentId: "document:page", documentPath: "/sales" },
      },
      {
        type: "output.capture.ready",
        payload: { viewId, documentId: "document:page", documentPath: "/costs" },
      },
      { type: "output.capture.unready", payload: { viewId } },
    ]);
    client.dispose();
  });

  test("runs only the captures addressed to its own view", async () => {
    const model = new FakeModel();
    const notebook = new LensProtocolClient(model.asAnyModel(), window);
    const page = new LensProtocolClient(model.asAnyModel(), window);
    const notebookHandler = vi.fn<OutputCaptureHandler>(async (command) =>
      outputCaptureAsset(command.requestId),
    );
    const pageHandler = vi.fn<OutputCaptureHandler>(async (command) =>
      outputCaptureAsset(command.requestId),
    );
    notebook.start();
    page.start();
    notebook.onOutputCapture(VIEW, notebookHandler);
    page.onOutputCapture(
      () => ({
        documentId: "document:page",
        documentPath: "/apps/sales",
        viewKey: "studio:sales",
        sourceKey: "notebooks/sales.py",
      }),
      pageHandler,
    );
    const [notebookReady, pageReady] = model.readiness;
    expect(pageReady?.payload).toEqual({
      viewId: expect.any(String),
      documentId: "document:page",
      documentPath: "/apps/sales",
      viewKey: "studio:sales",
      sourceKey: "notebooks/sales.py",
    });
    const pageViewId = pageReady?.payload.viewId ?? "";
    expect(pageViewId).not.toBe(notebookReady?.payload.viewId);

    model.emit(outputCaptureCommand(pageViewId));
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));

    expect(pageHandler).toHaveBeenCalledOnce();
    expect(notebookHandler).not.toHaveBeenCalled();
    expect(model.sent[0]?.message).toMatchObject({
      requestId: "capture-1",
      ok: true,
      payload: { viewId: pageViewId },
    });
    notebook.dispose();
    page.dispose();
  });

  test("returns one output image with exact request and cell correlation", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    const bytes = new Uint8Array([137, 80, 78, 71]);
    const handler = vi.fn<OutputCaptureHandler>(
      async (command: OutputCaptureCommand, signal: AbortSignal) => {
        expect(signal.aborted).toBe(false);
        return outputCaptureAsset(command.requestId, bytes);
      },
    );
    client.start();
    client.onOutputCapture(VIEW, handler);
    const command = outputCaptureCommand(model.viewId);

    model.emit(command);
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));

    expect(handler).toHaveBeenCalledWith(command, expect.any(AbortSignal));
    expect(model.sent[0]?.message).toEqual({
      protocol: "marimo-lens.response",
      version: WIDGET_TRANSPORT_VERSION,
      requestId: "capture-1",
      ok: true,
      revision: 7,
      payload: {
        outputCellId: "cell-1",
        viewId: model.readiness[0].payload.viewId,
        image: outputCaptureAsset(command.requestId).image,
      },
    });
    expect(new Uint8Array(model.sent[0]?.buffers[0] ?? new ArrayBuffer(0))).toEqual(bytes);
    client.dispose();
  });

  test("samples the current state revision after rasterization", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    let finish!: (asset: OutputCaptureAsset) => void;
    client.start();
    client.onOutputCapture(
      VIEW,
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );

    model.emit(outputCaptureCommand(model.viewId));
    model.state.revision = 11;
    finish(outputCaptureAsset("capture-1"));
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));

    expect(model.sent[0]?.message).toMatchObject({ requestId: "capture-1", revision: 11 });
    client.dispose();
  });

  test("answers capture commands while a handler is registered", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();

    const release = client.onOutputCapture(VIEW, async () => outputCaptureAsset("capture-1"));
    const viewId = model.viewId;
    model.emit(outputCaptureCommand(viewId));
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));

    release();
    model.emit(outputCaptureCommand(viewId, { requestId: "capture-2" }));
    await Promise.resolve();
    expect(model.sent).toHaveLength(1);
    client.dispose();
  });

  test("supersedes a pending capture with the newest request", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    let firstSignal: AbortSignal | undefined;
    let finishSecond!: (asset: OutputCaptureAsset) => void;
    const handler = vi.fn<OutputCaptureHandler>(
      (command: OutputCaptureCommand, signal: AbortSignal) => {
        if (command.requestId === "capture-1") {
          firstSignal = signal;
          return new Promise<OutputCaptureAsset>(() => {});
        }
        return new Promise<OutputCaptureAsset>((resolve) => {
          finishSecond = resolve;
        });
      },
    );
    client.start();
    client.onOutputCapture(VIEW, handler);

    model.emit(outputCaptureCommand(model.viewId));
    await vi.waitFor(() => expect(handler).toHaveBeenCalledOnce());
    model.emit(
      outputCaptureCommand(model.viewId, { requestId: "capture-2", outputCellId: "cell-2" }),
    );
    await vi.waitFor(() => expect(handler).toHaveBeenCalledTimes(2));

    expect(firstSignal?.aborted).toBe(true);
    expect(model.sent).toHaveLength(0);

    finishSecond(outputCaptureAsset("capture-2"));
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));
    expect(model.sent[0]?.message).toMatchObject({ requestId: "capture-2", ok: true });
    client.dispose();
  });

  test("bounds a stalled browser capture and permits the next request", async () => {
    vi.useFakeTimers();
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    const handler = vi
      .fn<() => Promise<OutputCaptureAsset>>()
      .mockImplementationOnce(() => new Promise(() => {}))
      .mockResolvedValueOnce(outputCaptureAsset("capture-2"));
    client.start();
    client.onOutputCapture(VIEW, handler);

    model.emit(outputCaptureCommand(model.viewId));
    await vi.advanceTimersByTimeAsync(15_000);
    expect(model.sent[0]?.message).toEqual(
      captureFailure("capture-1", "cell-1", "capture_timeout", expect.any(String)),
    );

    model.emit(
      outputCaptureCommand(model.viewId, { requestId: "capture-2", outputCellId: "cell-2" }),
    );
    await vi.runAllTimersAsync();
    expect(model.sent[1]?.message).toMatchObject({ requestId: "capture-2", ok: true });
    client.dispose();
  });

  test("aborts active capture when its handler releases ownership", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    let signal: AbortSignal | undefined;
    client.start();
    const release = client.onOutputCapture(VIEW, (_command, nextSignal) => {
      signal = nextSignal;
      return new Promise(() => {});
    });
    model.emit(outputCaptureCommand(model.viewId));
    await vi.waitFor(() => expect(signal).toBeDefined());

    release();

    expect(signal?.aborted).toBe(true);
    expect(model.readiness.at(-1)).toEqual(unreadyEvent(model.viewId));
    expect(model.sent).toHaveLength(0);
    client.dispose();
  });

  test("withdraws its view when the page unloads without a release", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    let signal: AbortSignal | undefined;
    const handler = vi.fn<OutputCaptureHandler>((_command, nextSignal) => {
      signal = nextSignal;
      return new Promise(() => {});
    });
    client.start();
    client.onOutputCapture(VIEW, handler);
    const viewId = model.viewId;
    model.emit(outputCaptureCommand(viewId));
    await vi.waitFor(() => expect(signal).toBeDefined());

    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false }));

    expect(signal?.aborted).toBe(true);
    expect(model.readiness.at(-1)).toEqual(unreadyEvent(viewId));
    model.emit(outputCaptureCommand(viewId, { requestId: "capture-2" }));
    await Promise.resolve();
    expect(handler).toHaveBeenCalledTimes(1);
    expect(model.sent).toHaveLength(0);
    client.dispose();
    expect(model.readiness).toHaveLength(2);
  });

  test("announces its view again when the back-forward cache restores the page", () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    client.onOutputCapture(VIEW, async () => outputCaptureAsset("unused"));
    const ready = model.readiness[0];

    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));

    expect(model.readiness).toEqual([ready, unreadyEvent(ready.payload.viewId), ready]);
    client.dispose();
  });

  test("leaves page transitions alone once disposed", () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    client.onOutputCapture(VIEW, async () => outputCaptureAsset("unused"));
    client.dispose();
    const announced = [...model.readiness];

    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));

    expect(model.readiness).toEqual(announced);
  });

  test("returns stable failures from the capture handler", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    client.onOutputCapture(VIEW, () =>
      Promise.reject(new LensProtocolError("output_unavailable", "Cell output is not visible")),
    );

    model.emit(outputCaptureCommand(model.viewId));
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));

    expect(model.sent[0]?.message).toEqual(
      captureFailure("capture-1", "cell-1", "output_unavailable", "Cell output is not visible"),
    );
    expect(model.sent[0]?.buffers).toHaveLength(0);
    client.dispose();
  });

  test("rejects binary commands and accepts additive capture fields", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    const handler = vi.fn<OutputCaptureHandler>(async () => outputCaptureAsset("capture-1"));
    client.start();
    client.onOutputCapture(VIEW, handler);

    model.emit(outputCaptureCommand(model.viewId), [new DataView(new ArrayBuffer(1))]);
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));

    expect(model.sent[0]?.message).toEqual(
      captureFailure("capture-1", "cell-1", "invalid_command", expect.any(String)),
    );
    expect(handler).not.toHaveBeenCalled();

    model.emit({
      ...outputCaptureCommand(model.viewId),
      payload: {
        ...outputCaptureCommand(model.viewId).payload,
        trace: "browser",
      },
    });
    await vi.waitFor(() => expect(model.sent).toHaveLength(2));

    expect(handler).toHaveBeenCalledOnce();
    expect(model.sent[1]?.message).toEqual({
      protocol: "marimo-lens.response",
      version: WIDGET_TRANSPORT_VERSION,
      requestId: "capture-1",
      ok: true,
      revision: 7,
      payload: {
        outputCellId: "cell-1",
        viewId: model.readiness[0].payload.viewId,
        image: outputCaptureAsset("capture-1").image,
      },
    });
    client.dispose();
  });

  test("rejects image metadata that identifies another request", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    client.onOutputCapture(VIEW, async () => outputCaptureAsset("another-request"));

    model.emit(outputCaptureCommand(model.viewId));
    await vi.waitFor(() => expect(model.sent).toHaveLength(1));

    expect(model.sent[0]?.message).toEqual(
      captureFailure("capture-1", "cell-1", "capture_failed", expect.any(String)),
    );
    client.dispose();
  });

  test("sends selection image bytes after registering the request", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    const bytes = new Uint8Array([137, 80, 78, 71]);
    const selection = selectionFixture();
    client.start();
    model.onCommand = (command) => model.emit(success(command, { selection }));

    await client.putSelection(selection, "replace", 3, bytes);

    expect(model.sent[0]?.message).toMatchObject({
      type: "selection.put",
      payload: { expectedRevision: 3, imageAction: "replace" },
    });
    expect(new Uint8Array(model.sent[0]?.buffers[0] ?? new ArrayBuffer(0))).toEqual(bytes);
    client.dispose();
  });

  test("rejects a selection whose image action and PNG disagree without sending it", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    const selection = selectionFixture();
    client.start();

    await expect(client.putSelection(selection, "replace", 3)).rejects.toMatchObject({
      code: "invalid_command",
    });
    await expect(
      client.putSelection(selection, "preserve", 3, new Uint8Array([137, 80, 78, 71])),
    ).rejects.toMatchObject({ code: "invalid_command" });
    expect(model.sent).toEqual([]);
    client.dispose();
  });

  test("sends what the person says about a request, and that Lens stops writing", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    model.onCommand = (command) => model.emit(success(command));

    await client.readRequest("e-opening-1");
    await client.setStanding({
      requestId: "selection-1",
      opening: "e-opening-1",
      standing: "withdrawn",
    });
    await client.setStanding({ requestId: "selection-1", opening: "e-opening-2", standing: null });
    await client.stopRecord();

    expect(model.sent.map(({ message }) => message)).toMatchObject([
      { type: "request.read", payload: { opening: "e-opening-1" } },
      {
        type: "standing.set",
        payload: { requestId: "selection-1", opening: "e-opening-1", standing: "withdrawn" },
      },
      {
        type: "standing.set",
        payload: { requestId: "selection-1", opening: "e-opening-2", standing: null },
      },
      { type: "record.stop", payload: {} },
    ]);
    client.dispose();
  });

  test("routes durable responses and transient events independently", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    const attended = vi.fn<(event: AttentionEvent) => void>();
    client.start();
    client.onAttention(attended);

    const request = client.activateSelection("selection-2", 4);
    const command = model.sent[0]?.message;
    if (!command || !isClientCommand(command)) {
      throw new Error("Expected Lens command");
    }
    model.emit({
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.reveal",
      payload: {
        id: "reveal-1",
        steps: [{ address: { kind: "cell", cellId: "cell-2" }, message: "Updated the chart." }],
        durationMs: 8000,
        displayHint: "compact",
      },
      trace: "python",
    });
    model.emit({
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.activity.start",
      payload: {
        activityId: "activity-1",
        address: { kind: "cell", cellId: "cell-3" },
        durationMs: 8000,
        label: "On it",
        message: "Updating the table.",
      },
    });
    model.emit({
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.activity.stop",
      payload: { activityId: "activity-1" },
    });
    model.emit({
      ...success(command, { selectionId: "selection-2", trace: "python" }),
      trace: "python",
    });

    await expect(request).resolves.toMatchObject({ revision: 5 });
    expect(attended).toHaveBeenCalledTimes(3);
    expect(attended.mock.calls.map(([event]) => event.type)).toEqual([
      "attention.reveal",
      "attention.activity.start",
      "attention.activity.stop",
    ]);
    expect(attended.mock.calls[0]?.[0]).toEqual({
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.reveal",
      payload: {
        id: "reveal-1",
        steps: [{ address: { kind: "cell", cellId: "cell-2" }, message: "Updated the chart." }],
        durationMs: 8000,
      },
    });
    expect(attended.mock.calls[1]?.[0]).toMatchObject({
      type: "attention.activity.start",
      payload: {
        activityId: "activity-1",
        address: { kind: "cell", cellId: "cell-3" },
        durationMs: 8000,
      },
    });
    client.dispose();
  });

  test("reports listener failures after notifying the remaining subscribers", () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    const event: AttentionEvent = {
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.activity.stop",
      payload: { activityId: "activity-1" },
    };
    const second = vi.fn<(event: AttentionEvent) => void>();
    client.start();
    client.onAttention(() => {
      throw new Error("listener failed");
    });
    client.onAttention(second);

    expect(() => model.emit(event)).toThrow("listener failed");
    expect(second).toHaveBeenCalledWith(event);
    client.dispose();
  });

  test("sends reopen and refresh commands", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    model.onCommand = (command) =>
      model.emit(
        success(command, command.type === "selection.reopen" ? { selectionId: "selection-1" } : {}),
      );

    await client.reopenSelection({
      selectionId: "selection-1",
      opening: "e-opening-1",
      documentId: "document-2",
      documentPath: "/notebook",
      expectedRevision: 7,
    });

    expect(model.sent.map(({ message }) => message)).toMatchObject([
      {
        type: "selection.reopen",
        payload: {
          selectionId: "selection-1",
          opening: "e-opening-1",
          documentId: "document-2",
          documentPath: "/notebook",
          expectedRevision: 7,
        },
      },
    ]);
    client.dispose();
  });

  test("reads a recorded image by its digest, with its one PNG buffer", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    const sha256 = "a".repeat(64);
    const png = new Uint8Array([137, 80, 78, 71]);
    model.onCommand = (command) =>
      model.emit(success(command, { sha256 }), [new DataView(png.buffer)]);

    await expect(client.getImage(sha256)).resolves.toEqual(png);
    model.onCommand = (command) =>
      model.emit(success(command, { sha256: "b".repeat(64) }), [new DataView(png.buffer)]);
    await expect(client.getImage(sha256)).rejects.toMatchObject({
      code: "invalid_response",
    });
    client.dispose();
  });

  test("reads the related requests of the selection it names and rejects one of another", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    const related = {
      selectionId: "selection-1",
      history: "partial",
      requests: [
        {
          id: "s1",
          label: "S1",
          note: "Drop refunds",
          asker: null,
          resolvedAt: "2026-07-14T09:00:00Z",
        },
      ],
      omitted: 0,
    };
    model.onCommand = (command) => model.emit(success(command, { related }));

    await expect(client.getRelated("selection-1")).resolves.toEqual(related);
    expect(model.sent.at(-1)?.message).toMatchObject({
      type: "related.get",
      payload: { selectionId: "selection-1" },
    });
    model.onCommand = (command) =>
      model.emit(success(command, { related: { ...related, selectionId: "selection-2" } }));
    await expect(client.getRelated("selection-1")).rejects.toMatchObject({
      code: "invalid_response",
    });
    model.onCommand = (command) =>
      model.emit(
        success(command, {
          related: { ...related, requests: [{ ...related.requests[0], note: "x".repeat(501) }] },
        }),
      );
    await expect(client.getRelated("selection-1")).rejects.toMatchObject({
      code: "invalid_response",
    });
    client.dispose();
  });

  test("rejects a reply that carries a buffer", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    model.onCommand = (command) =>
      model.emit(success(command), [new DataView(new Uint8Array([137, 80, 78, 71]).buffer)]);

    await expect(client.deleteSelection("selection-1", 3)).rejects.toMatchObject({
      code: "invalid_response",
    });
    client.dispose();
  });

  test("accepts a repeated mark acknowledgment at the current revision", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    model.onCommand = (command) => model.emit({ ...success(command), revision: 7 });

    await expect(client.acknowledgeMark("mark-1", 7)).resolves.toMatchObject({ revision: 7 });
    await expect(client.deleteSelection("selection-1", 7)).rejects.toMatchObject({
      code: "invalid_response",
    });
    client.dispose();
  });

  test("surfaces server errors and validates mutation revisions", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    model.onCommand = (command) =>
      model.emit({
        protocol: "marimo-lens.response",
        version: WIDGET_TRANSPORT_VERSION,
        requestId: command.requestId,
        ok: false,
        revision: 7,
        payload: {},
        error: { code: "revision_conflict", message: "Refresh canonical state" },
      });

    await expect(client.deleteSelection("selection-1", 4)).rejects.toMatchObject({
      code: "revision_conflict",
      revision: 7,
    });

    model.onCommand = (command) =>
      model.emit({ ...success(command, { selectionId: "selection-1" }), revision: 4 });
    await expect(client.activateSelection("selection-1", 4)).rejects.toMatchObject({
      code: "invalid_response",
      revision: 4,
    });
    client.dispose();
  });

  test("a read gives up without a reply, and a change waits for a busy kernel", async () => {
    vi.useFakeTimers();
    const model = new FakeModel();
    let sent: ClientCommand | undefined;
    model.onCommand = (command) => {
      sent = command;
    };
    const client = new LensProtocolClient(model.asAnyModel(), window);
    client.start();
    const waited: Array<boolean> = [];
    client.waiting.subscribe(() => waited.push(client.waiting.get()));
    await Promise.all([
      expect(client.getImage("a".repeat(64))).rejects.toMatchObject({ code: "timeout" }),
      vi.advanceTimersByTimeAsync(20_000),
    ]);
    expect(waited).toEqual([]);

    const change = client.readRequest("e-opening-1");
    await vi.advanceTimersByTimeAsync(3_600_000);
    expect(waited).toEqual([true]);
    model.emit(success(sent!));
    await expect(change).resolves.toMatchObject({ ok: true });
    expect(waited).toEqual([true, false]);
    client.dispose();
  });

  test("rejects a change the host could not deliver", async () => {
    const model = new FakeModel();
    const client = new LensProtocolClient(
      Object.assign(model.asAnyModel(), {
        send: () => Promise.reject(new TypeError("Failed to fetch")),
      }),
      window,
    );
    client.start();
    await expect(client.readRequest("e-opening-1")).rejects.toMatchObject({
      code: "undelivered",
      message: "Lens could not reach the kernel. Try again.",
    });
    client.dispose();
  });
});

function success(command: ClientCommand, payload: LensResponse["payload"] = {}): LensResponse {
  return {
    protocol: "marimo-lens.response",
    version: WIDGET_TRANSPORT_VERSION,
    requestId: command.requestId,
    ok: true,
    // A selection mutation advances the revision it expected, and other
    // commands answer with the current one.
    revision: "expectedRevision" in command.payload ? command.payload.expectedRevision + 1 : 4,
    payload,
  };
}

type OutputCaptureCommandOptions = {
  requestId?: string;
  outputCellId?: string;
};

/** A capture the kernel addresses to the view `viewId`. */
function outputCaptureCommand(
  viewId: string,
  overrides: OutputCaptureCommandOptions = {},
): OutputCaptureCommand {
  return {
    protocol: "marimo-lens.command",
    version: WIDGET_TRANSPORT_VERSION,
    requestId: overrides.requestId ?? "capture-1",
    type: "output.capture",
    payload: {
      viewId,
      outputCellId: overrides.outputCellId ?? "cell-1",
    },
  };
}

function outputCaptureAsset(
  requestId: string,
  bytes = new Uint8Array([137, 80, 78, 71]),
): OutputCaptureAsset {
  return {
    image: {
      status: "available",
      id: `image:${requestId}`,
      mediaType: "image/png",
      width: 640,
      height: 480,
      sha256: "a".repeat(64),
      capturedAt: "2026-07-18T10:01:00Z",
    },
    bytes,
  };
}

function captureFailure(
  requestId: string,
  outputCellId: string,
  code: string,
  message: string,
): LensResponse {
  return {
    protocol: "marimo-lens.response",
    version: WIDGET_TRANSPORT_VERSION,
    requestId,
    ok: false,
    revision: 7,
    payload: { outputCellId, viewId: expect.any(String) },
    error: { code, message },
  };
}

function unreadyEvent(viewId: string): OutputCaptureReadinessEvent {
  return {
    protocol: "marimo-lens.event",
    version: WIDGET_TRANSPORT_VERSION,
    type: "output.capture.unready",
    payload: { viewId },
  };
}

function isReadinessEvent(message: ModelMessage): message is OutputCaptureReadinessEvent {
  return (
    message.protocol === "marimo-lens.event" &&
    "type" in message &&
    (message.type === "output.capture.ready" || message.type === "output.capture.unready")
  );
}

function isClientCommand(message: ModelMessage): message is ClientCommand {
  return (
    message.protocol === "marimo-lens.command" &&
    "type" in message &&
    message.type !== "output.capture"
  );
}

function copyArrayBuffer(buffer: ArrayBuffer | ArrayBufferView): ArrayBuffer {
  if (!ArrayBuffer.isView(buffer)) {
    return buffer;
  }
  const bytes = new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
  return new Uint8Array(bytes).buffer;
}
