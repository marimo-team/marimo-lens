import { readFileSync } from "node:fs";
import { parse } from "valibot";
import { describe, expect, test } from "vite-plus/test";

import type { Selection, TransportRecord } from "../src/index";

import {
  ANALYST,
  ActivateSelectionCommandSchema,
  AuthorSchema,
  AttentionActivityStartEventSchema,
  AttentionActivityStopEventSchema,
  AttentionRevealEventSchema,
  ClientCommandSchema,
  DeleteSelectionCommandSchema,
  LensStateSchema,
  PutSelectionCommandSchema,
  SelectionSchema,
  OutputCaptureReadinessEventSchema,
  OutputCaptureResponsePayloadSchema,
  WIDGET_TRANSPORT_VERSION,
  parseOutputCaptureCommand,
  NO_AGENTS,
  parseAgentsTrait,
  parseCellNamesTrait,
  parseRecordTrait,
  parseContract,
  parseLensResponse,
  parseLensState,
  parseRequestsTrait,
  textOn,
  parseTargetMedia,
  parseTransportEnvelope,
} from "../src/index";
import { selectionFixture } from "./fixtures";

describe("transport envelope", () => {
  test("decodes object discriminators and preserves the message body", () => {
    const message = {
      protocol: "marimo-lens.response",
      requestId: "request-1",
      type: "selection.put",
      payload: { selectionId: "selection-1" },
    };

    expect(parseTransportEnvelope(message)).toEqual(message);
  });

  test.each([null, undefined, "kernel.status", { protocol: "marimo-lens.response", requestId: 7 }])(
    "rejects %o",
    (value) => {
      expect(parseTransportEnvelope(value)).toBeNull();
    },
  );
});

describe("selection contracts", () => {
  test("accepts empty notes and every snapshot lifecycle state", () => {
    const metadata = {
      id: "image:selection-1",
      mediaType: "image/png" as const,
      width: 800,
      height: 600,
      sha256: "a".repeat(64),
      capturedAt: "2026-07-14T10:01:00Z",
    };
    for (const snapshot of [
      { status: "pending" as const },
      { status: "available" as const, ...metadata },
      {
        status: "failed" as const,
        capturedAt: metadata.capturedAt,
        error: "Canvas blocked",
      },
      { status: "outdated" as const, ...metadata },
    ]) {
      expect(
        parseContract(SelectionSchema, selectionFixture({ note: "", snapshot }), "selection"),
      ).toMatchObject({ label: "S1", note: "", snapshot });
    }
  });

  test("projects supported fields from additive selection state", () => {
    const canonical = selectionFixture({
      previousResolution: {
        opening: "e-opening-1",
        summary: "Updated the label and verified the chart.",
      },
      opening: "e-opening-2",
    });
    const projected = parseContract(
      LensStateSchema,
      {
        revision: 3,
        nextLabel: "S2",
        currentSelectionId: "selection-1",
        selections: [
          {
            ...canonical,
            sourceRevision: 7,
            anchor: { ...canonical.anchor, pixelRatio: 2 },
            snapshot: { ...canonical.snapshot, colorSpace: "srgb" },
          },
        ],
        runtimeRevision: 11,
      },
      "state",
    );

    expect(projected).toEqual({
      revision: 3,
      nextLabel: "S2",
      currentSelectionId: "selection-1",
      selections: [canonical],
    });
  });

  test("rejects state that repeats a selection", () => {
    expect(() =>
      parseContract(
        LensStateSchema,
        {
          revision: 3,
          nextLabel: "S2",
          currentSelectionId: "selection-1",
          selections: [selectionFixture(), selectionFixture()],
        },
        "state",
      ),
    ).toThrow("Selection ids and labels must be unique");
  });

  test("rejects a current selection that the state does not hold", () => {
    expect(() =>
      parseContract(
        LensStateSchema,
        {
          revision: 3,
          nextLabel: "S2",
          currentSelectionId: "missing",
          selections: [selectionFixture()],
        },
        "state",
      ),
    ).toThrow("Current selection must identify a stored selection");
  });
  test.each([
    { file: "cell-names.json", parse: parseCellNamesTrait },
    { file: "selection-state.json", parse: parseLensState },
  ])("reads the trait value in $file", ({ file, parse }) => {
    const value = readFixture(file);

    expect(parse(value)).toEqual(value);
  });

  test("requires positive rectangles contained by the target", () => {
    expect(() =>
      parseContract(
        SelectionSchema,
        selectionFixture({
          anchor: { kind: "rect", x: 0.8, y: 0.2, width: 0.3, height: 0.2 },
        }),
        "selection",
      ),
    ).toThrow("Selection rectangle extends beyond its target");
  });

  test("accepts notebook and DOM target contracts", () => {
    const targets = [
      {
        kind: "notebook" as const,
        cellIds: ["cell-1"],
        documentId: "document-1",
        documentPath: "/",
      },
      {
        kind: "dom" as const,
        sources: [],
        cellIds: [],
        documentId: "document-1",
        documentPath: "/dashboard/",
        domSelector: "#forecast-summary",
      },
    ];

    for (const target of targets) {
      expect(
        parseContract(SelectionSchema, selectionFixture({ target }), "selection").target,
      ).toEqual(target);
    }

    const unordered = selectionFixture({
      target: {
        kind: "dom",
        sources: [
          { cellId: "cell-a", selector: null },
          { cellId: "cell-b", selector: "summary.total" },
        ],
        cellIds: ["cell-b", "cell-a"],
        documentId: "document-1",
        documentPath: "/dashboard/",
        domSelector: "#forecast-summary",
      },
    });
    expect(parseContract(SelectionSchema, unordered, "selection").target.cellIds).toEqual([
      "cell-a",
      "cell-b",
    ]);
    expect(() =>
      parseContract(
        SelectionSchema,
        {
          ...unordered,
          target: {
            ...unordered.target,
            sources: [{ cellId: "another-cell", selector: "summary.total" }],
          },
        },
        "selection",
      ),
    ).toThrow("Notebook sources must belong to the target cells");
  });

  test("matches Python text, timestamp, geometry, and error bounds", () => {
    const pending = selectionFixture({ snapshot: { status: "pending" } });
    for (const selection of [
      { ...pending, id: "x".repeat(129) },
      { ...pending, note: "bad\ud800text" },
      { ...pending, note: "bad text\ud800" },
      { ...pending, createdAt: "2026-02-30T10:01:00Z" },
      { ...pending, createdAt: "2026-07-20T10:01:00" },
      { ...pending, createdAt: "2026-07-20T10:01:00+00:60" },
      { ...pending, createdAt: "2026-07-20T10:01:00+24:00" },
    ]) {
      expect(() => parseContract(SelectionSchema, selection, "selection")).toThrow(
        "selection failed contract validation",
      );
    }

    for (const blank of ["\u0085", "\ufeff", "\u001c"]) {
      expect(() =>
        parseContract(
          ActivateSelectionCommandSchema,
          {
            protocol: "marimo-lens.command",
            version: WIDGET_TRANSPORT_VERSION,
            requestId: "request-1",
            type: "selection.activate",
            payload: { selectionId: blank, expectedRevision: 0 },
          },
          "command",
        ),
      ).toThrow("String must not be blank");
    }

    expect(
      parseContract(
        SelectionSchema,
        selectionFixture({
          anchor: { kind: "rect", x: 0, y: 0, width: 1e-20, height: 1e-20 },
        }),
        "selection",
      ),
    ).toMatchObject({ anchor: { width: 1e-20, height: 1e-20 } });

    const failed = {
      protocol: "marimo-lens.response",
      version: WIDGET_TRANSPORT_VERSION,
      requestId: "request-1",
      ok: false,
      revision: 1,
      payload: {},
      error: { code: "x".repeat(129), message: "x" },
    };
    expect(() => parseLensResponse(failed)).toThrow("Expected <=128");
    expect(() =>
      parseLensResponse({ ...failed, error: { code: "capture_failed", message: "x".repeat(501) } }),
    ).toThrow("Expected <=500");
  });

  test.each([
    {
      schema: PutSelectionCommandSchema,
      type: "selection.put",
      payload: { selection: selectionFixture(), imageAction: "replace" },
    },
    {
      schema: ActivateSelectionCommandSchema,
      type: "selection.activate",
      payload: { selectionId: "selection-1" },
    },
    {
      schema: DeleteSelectionCommandSchema,
      type: "selection.delete",
      payload: { selectionId: "selection-1" },
    },
  ])("rejects $type with a missing expected revision", ({ schema, type, payload }) => {
    const command = {
      protocol: "marimo-lens.command",
      version: WIDGET_TRANSPORT_VERSION,
      requestId: "request-1",
      type,
      payload,
    };
    expect(() => parseContract(schema, command, "command")).toThrow('Expected "expectedRevision"');
  });

  test.each([
    { status: "pending", imageAction: "clear" },
    { status: "available", imageAction: "replace" },
  ] as const)("accepts $imageAction for a $status snapshot", ({ status, imageAction }) => {
    expect(parsePut(status, imageAction).payload.imageAction).toBe(imageAction);
  });

  test.each([
    { status: "available", imageAction: "clear" },
    { status: "pending", imageAction: "replace" },
  ] as const)("rejects $imageAction for a $status snapshot", ({ status, imageAction }) => {
    expect(() => parsePut(status, imageAction)).toThrow(
      "Snapshot status does not match imageAction",
    );
  });

  describe("attention events", () => {
    const step = {
      address: { kind: "cell", cellId: "BYtC" },
      label: "Updated chart",
      message: "Updated the aggregation.",
    };
    const reveal = {
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.reveal",
      payload: { id: "reveal-1", steps: [step], durationMs: 8000 },
    };
    const activity = {
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "attention.activity.start",
      payload: {
        activityId: "activity-1",
        address: {
          kind: "selection",
          selectionId: "selection-1",
          revision: 4,
          label: "S1",
          target: { kind: "notebook", cellIds: ["cell-1"] },
        },
        durationMs: 8000,
        label: "On it",
        message: "Updating the aggregation.",
      },
    };

    test.each([
      { name: "a timed reveal", schema: AttentionRevealEventSchema, value: reveal },
      {
        name: "a held reveal",
        schema: AttentionRevealEventSchema,
        value: { ...reveal, payload: { id: "held", steps: [step] } },
      },
      {
        name: "work on a chat request with no cell",
        schema: AttentionActivityStartEventSchema,
        value: { ...activity, payload: { activityId: "e-chat", durationMs: 300_000 } },
      },
      { name: "a timed activity", schema: AttentionActivityStartEventSchema, value: activity },
      {
        name: "a persistent activity",
        schema: AttentionActivityStartEventSchema,
        value: {
          ...activity,
          payload: { activityId: "activity-1", address: activity.payload.address },
        },
      },
      {
        name: "an activity stop",
        schema: AttentionActivityStopEventSchema,
        value: {
          protocol: "marimo-lens.event",
          version: WIDGET_TRANSPORT_VERSION,
          type: "attention.activity.stop",
          payload: { activityId: "activity-1" },
        },
      },
      {
        name: "a reveal with fields this version does not know",
        schema: AttentionRevealEventSchema,
        value: { ...reveal, trace: "python", payload: { ...reveal.payload, trace: "python" } },
        expected: reveal,
      },
    ])("reads $name", ({ schema, value, expected }) => {
      expect(parseContract(schema, value, "event")).toEqual(expected ?? value);
    });

    test.each([
      {
        name: "a reveal without steps",
        schema: AttentionRevealEventSchema,
        value: { ...reveal, payload: { ...reveal.payload, steps: [] } },
      },
      {
        name: "a zero duration",
        schema: AttentionRevealEventSchema,
        value: { ...reveal, payload: { ...reveal.payload, durationMs: 0 } },
      },
      {
        name: "a fractional duration",
        schema: AttentionRevealEventSchema,
        value: { ...reveal, payload: { ...reveal.payload, durationMs: 1.5 } },
      },
      {
        name: "a duration past five minutes",
        schema: AttentionRevealEventSchema,
        value: { ...reveal, payload: { ...reveal.payload, durationMs: 300_001 } },
      },
      {
        name: "a reveal past 16 steps",
        schema: AttentionRevealEventSchema,
        value: {
          ...reveal,
          payload: { ...reveal.payload, steps: Array.from({ length: 17 }, () => ({ ...step })) },
        },
      },
      {
        name: "a label past 40 units",
        schema: AttentionActivityStartEventSchema,
        value: { ...activity, payload: { ...activity.payload, label: "x".repeat(41) } },
      },
      {
        name: "a selector address",
        schema: AttentionActivityStartEventSchema,
        value: {
          ...activity,
          payload: { ...activity.payload, address: { kind: "selector", selector: "#projection" } },
        },
      },
      {
        name: "a selection address without its revision",
        schema: AttentionActivityStartEventSchema,
        value: {
          ...activity,
          payload: {
            ...activity.payload,
            address: { kind: "selection", selectionId: "selection-1" },
          },
        },
      },
    ])("rejects $name", ({ schema, value }) => {
      expect(() => parseContract(schema, value, "event")).toThrow(
        "event failed contract validation",
      );
    });
  });
});

test("target media names a page or a time span that ends after it starts", () => {
  expect(parseTargetMedia({ path: "report.pdf", page: 2 })).toEqual({
    path: "report.pdf",
    page: 2,
  });
  expect(parseTargetMedia({ path: "animation.mp4", start: 3.2 })).toEqual({
    path: "animation.mp4",
    start: 3.2,
  });
  expect(() => parseTargetMedia({ path: "animation.mp4", start: 4, end: 4 })).toThrow(
    "Media end must come after its start",
  );
  expect(() => parseTargetMedia({ path: "report.pdf", sheet: 1 })).toThrow('received "sheet"');
});

describe("mark authors and comments", () => {
  const claude = { kind: "agent" as const, name: "Claude", color: "crimson" as const };
  const comment = {
    id: "comment-1",
    author: claude,
    text: "Checked.",
    createdAt: "2026-07-14T10:02:00Z",
  };

  test.each([
    ANALYST,
    claude,
    { kind: "person" as const, name: "A".repeat(64), color: "blue" as const },
  ])("accepts the author $name", (author) => {
    expect(parseContract(AuthorSchema, author, "author")).toEqual(author);
  });

  test.each([
    { ...claude, color: "#d97757" },
    { ...claude, color: "Crimson" },
    { ...claude, color: "orange" },
    { ...claude, name: "" },
    { ...claude, name: "A".repeat(65) },
    { ...claude, kind: "robot" },
  ])("rejects the author %o", (author) => {
    expect(() => parseContract(AuthorSchema, author, "author")).toThrow(
      "author failed contract validation",
    );
  });

  test("a selection holds at most 32 comments, each with text", () => {
    const comments = Array.from({ length: 32 }, (_, index) => ({
      ...comment,
      id: `comment-${index}`,
    }));

    expect(parseSelectionFixture({ comments }).comments).toHaveLength(32);
    expect(() => parseSelectionFixture({ comments: [...comments, comment] })).toThrow(
      "Expected <=32",
    );
    expect(() => parseSelectionFixture({ comments: [{ ...comment, text: "" }] })).toThrow(
      "String must not be blank",
    );
  });

  test.each([{ documentId: "doc" }, { documentPath: "/" }])(
    "a notebook target needs both document fields when it carries %o",
    (document) => {
      const target = { kind: "notebook", cellIds: ["cell-1"], ...document };
      expect(() =>
        parseContract(SelectionSchema, { ...selectionFixture(), target }, "selection"),
      ).toThrow("names its document by both id and path");
    },
  );

  test("a notebook target may name no document, and a DOM target must", () => {
    const mark = selectionFixture({ author: claude });

    expect(
      parseContract(
        SelectionSchema,
        { ...mark, target: { kind: "notebook", cellIds: ["cell-1"] } },
        "selection",
      ).target,
    ).toEqual({ kind: "notebook", cellIds: ["cell-1"] });
    expect(() =>
      parseContract(
        SelectionSchema,
        {
          ...mark,
          target: { kind: "dom", cellIds: ["cell-1"], sources: [], domSelector: "#report" },
        },
        "selection",
      ),
    ).toThrow('Expected "documentId"');
  });

  test("a target names the view and notebook source its document shows", () => {
    const target = {
      kind: "dom",
      cellIds: [],
      sources: [],
      documentId: "doc",
      documentPath: "/studio/report",
      viewKey: "report",
      sourceKey: "sales.py",
      domSelector: "#banner",
    };
    const parsed = (keys: Record<string, string>) =>
      parseContract(
        SelectionSchema,
        { ...selectionFixture(), target: { ...target, ...keys } },
        "selection",
      ).target;

    expect(parsed({})).toEqual(target);
    expect(parsed({ viewKey: "v".repeat(128) })).toMatchObject({ viewKey: "v".repeat(128) });
    expect(() => parsed({ viewKey: "v".repeat(129) })).toThrow("Expected <=128");
    expect(() => parsed({ sourceKey: "   " })).toThrow("must not be blank");
    expect(
      parseContract(
        SelectionSchema,
        {
          ...selectionFixture({ author: claude }),
          target: { kind: "notebook", cellIds: ["cell-1"], sourceKey: "sales.py" },
        },
        "selection",
      ).target,
    ).toEqual({ kind: "notebook", cellIds: ["cell-1"], sourceKey: "sales.py" });
  });

  test.each([
    { color: "#ffff00", darken: 0, text: "#0f172a" },
    { color: "#ffff00", darken: 0.14, text: "#0f172a" },
    { color: "#0880ea", darken: 0, text: "#0f172a" },
    { color: "#0b68cb", darken: 0, text: "#f8fafc" },
    { color: "#7c3aed", darken: 0.14, text: "#f8fafc" },
  ])("reads $text on $color darkened by $darken", ({ color, darken, text }) => {
    expect(textOn(color, darken)).toBe(text);
  });
});

test("the browser and the kernel speak the same protocol version", () => {
  const python = readFileSync(
    new URL(
      "../../marimo-lens/src/marimo_lens/_adapters/anywidget/protocol/messages.py",
      import.meta.url,
    ),
    "utf8",
  );

  expect(python).toMatch(new RegExp(`^PROTOCOL_VERSION = ${WIDGET_TRANSPORT_VERSION}$`, "m"));
});

describe("selection anchor frames", () => {
  test("reads the frame a mark sits on and rejects bounds outside the target", () => {
    const frame = { path: "div > canvas", bounds: { x: 0, y: 0, width: 0.5, height: 1 } };
    const anchor = { kind: "point" as const, x: 0.25, y: 0.5, frame };

    expect(
      parseContract(SelectionSchema, selectionFixture({ anchor }), "selection").anchor,
    ).toEqual(anchor);
    expect(() =>
      parseContract(
        SelectionSchema,
        selectionFixture({
          anchor: { ...anchor, frame: { ...frame, bounds: { ...frame.bounds, x: 0.75 } } },
        }),
        "selection",
      ),
    ).toThrow("DOM hint bounds extend beyond their target");
  });
});

test("an output capture response tolerates fields this version does not know", () => {
  const image = {
    status: "available",
    id: "image:capture-1",
    mediaType: "image/png",
    width: 640,
    height: 480,
    sha256: "a".repeat(64),
    capturedAt: "2026-07-19T10:00:00Z",
  };

  expect(
    parseContract(
      OutputCaptureResponsePayloadSchema,
      { outputCellId: "cell-view", viewId: "view-1", image, trace: "browser" },
      "payload",
    ),
  ).toEqual({ outputCellId: "cell-view", viewId: "view-1", image });
});

describe("output capture addressing", () => {
  const command = {
    protocol: "marimo-lens.command",
    version: WIDGET_TRANSPORT_VERSION,
    requestId: "capture-1",
    type: "output.capture",
    payload: { viewId: "view-1", outputCellId: "cell-view" },
  };

  test("a capture command names the one view that captures", () => {
    expect(parseOutputCaptureCommand(command).payload).toEqual({
      viewId: "view-1",
      outputCellId: "cell-view",
    });
    expect(() =>
      parseOutputCaptureCommand({ ...command, payload: { outputCellId: "cell-view" } }),
    ).toThrow('Expected "viewId"');
  });

  test("a ready view names its document and the keys its host gave it", () => {
    const ready = {
      protocol: "marimo-lens.event",
      version: WIDGET_TRANSPORT_VERSION,
      type: "output.capture.ready",
      payload: {
        viewId: "view-1",
        documentId: "document:page",
        documentPath: "/apps/sales",
        viewKey: "studio:sales",
        sourceKey: "notebooks/sales.py",
      },
    };

    expect(parse(OutputCaptureReadinessEventSchema, ready)).toEqual(ready);
    expect(() =>
      parse(OutputCaptureReadinessEventSchema, {
        ...ready,
        payload: { viewId: "view-1", documentPath: "/apps/sales" },
      }),
    ).toThrow('Expected "documentId"');
    expect(() =>
      parse(OutputCaptureReadinessEventSchema, {
        ...ready,
        payload: { ...ready.payload, viewKey: " " },
      }),
    ).toThrow("String must not be blank");
    expect(
      parse(OutputCaptureReadinessEventSchema, {
        ...ready,
        type: "output.capture.unready",
        payload: { viewId: "view-1" },
      }).payload,
    ).toEqual({ viewId: "view-1" });
  });
});

describe("cell names", () => {
  test("reads every cell by its ID, with its name or null for an unnamed cell", () => {
    const names = { Hbol: "imports", vblA: null };

    expect(parseCellNamesTrait(names)).toEqual(names);
  });

  test("rejects more names than the kernel sends", () => {
    expect(() =>
      parseCellNamesTrait(
        Object.fromEntries(Array.from({ length: 1001 }, (_, i) => [`c${i}`, `cell_${i}`])),
      ),
    ).toThrow("Expected <=1000");
  });
});

describe("requests", () => {
  const states = readFixture("requests.json");
  const chat = states["open chat"];
  const interrupted = states.interrupted;
  const replied = states["replied at a cell"];
  const read = states.read;
  const { label: _label, ...unlabeled } = replied;
  const { selection: _selection, ...unplaced } = interrupted;
  const { resolvedAt: _resolvedAt, ...unresolved } = replied;
  const { readAt: _readAt, ...unread } = read;

  test("reads every state in requests.json", () => {
    const requests = Object.values(states);

    expect(parseRequestsTrait(requests)).toEqual(requests);
    expect(parseRequestsTrait([])).toEqual([]);
  });

  test.each([
    { name: "a chat request with a label", request: { ...chat, label: "S1" } },
    { name: "a selection request without its label", request: unlabeled },
    {
      name: "an open selection that no kernel interrupted",
      request: { ...interrupted, interrupted: undefined },
    },
    { name: "an interrupted request without a selection to reopen", request: unplaced },
    { name: "a reply without its time", request: unresolved },
    { name: "a read request without its time", request: unread },
    { name: "a state outside open, replied, and read", request: { ...replied, state: "settled" } },
    {
      name: "a question about lost code that is not lost",
      request: { ...read, question: { about: "undone" } },
    },
    {
      name: "a question about one standing alone",
      request: {
        ...read,
        question: {
          about: "disagreement",
          said: [{ standing: "confirmed", by: "Ana", at: "2026-07-14T11:00:00Z" }],
        },
      },
    },
    {
      name: "an agent's answer without a standing",
      request: {
        ...read,
        question: {
          about: "answer",
          standing: null,
          quote: "Never mind.",
          by: "Claude",
          at: "2026-07-14T11:00:00Z",
        },
      },
    },
    {
      name: "a loss in code that lost nothing",
      request: { ...read, code: { lostBy: { kind: "file", at: "2026-07-14T11:00:00Z" } } },
    },
    {
      name: "a receipt at a cell and at a DOM target",
      request: {
        ...replied,
        receipt: { cellId: "PKri", target: { kind: "dom" } },
      },
    },
  ])("rejects $name", ({ request }) => {
    expect(() => parseRequestsTrait([request])).toThrow("Lens requests failed contract validation");
  });

  test("rejects a request listed twice", () => {
    expect(() => parseRequestsTrait([chat, { ...chat }])).toThrow("Request ids must be unique");
  });
});

test("the record is a file beside the notebook or this session", () => {
  const { notebook, session } = readFixture("record.json");

  const unsaved = { keeps: "notebook", path: null } as const;
  expect(parseRecordTrait(unsaved)).toEqual(unsaved);
  expect(parseRecordTrait(notebook)).toEqual(notebook);
  expect(parseRecordTrait(session)).toEqual(session);
  expect(() => parseRecordTrait({ keeps: "notebook" })).toThrow('Expected "path"');
});

describe("record commands", () => {
  const document = { documentId: "doc", documentPath: "/", expectedRevision: 3 };

  test.each([
    selectionCommand("request.read", { opening: "e-opening-1" }),
    selectionCommand("standing.set", {
      requestId: "selection-1",
      opening: "e-opening-1",
      standing: "withdrawn",
    }),
    selectionCommand("standing.set", {
      requestId: "selection-1",
      opening: "e-opening-1",
      standing: null,
    }),
    selectionCommand("record.stop", {}),
    selectionCommand("image.get", { sha256: "a".repeat(64) }),
    selectionCommand("selection.reopen", {
      selectionId: "selection-1",
      opening: "e-opening-1",
      ...document,
    }),
    selectionCommand("selection.reopen", {
      selectionId: "selection-1",
      opening: "e-opening-1",
      ...document,
      viewKey: "report",
      sourceKey: "sales.py",
    }),
  ])("reads $type $payload", (value) => {
    expect(parseContract(ClientCommandSchema, value, "command")).toEqual(value);
  });

  test.each([
    selectionCommand("request.read", { requestId: "selection-1" }),
    selectionCommand("standing.set", { requestId: "selection-1", standing: "withdrawn" }),
    selectionCommand("standing.set", { requestId: "selection-1", opening: "", standing: null }),
    selectionCommand("standing.set", {
      requestId: "selection-1",
      opening: "e-opening-1",
      standing: "kept",
    }),
    selectionCommand("image.get", { sha256: "../../secrets" }),
    selectionCommand("selection.reopen", { selectionId: "selection-1", ...document }),
  ])("rejects $type with a payload outside its contract", (value) => {
    expect(() => parseContract(ClientCommandSchema, value, "command")).toThrow(
      "command failed contract validation",
    );
  });
});

describe("agents", () => {
  test("an analyst picks an agent by its ID, or lets Lens pick with null", () => {
    expect(
      parseContract(ClientCommandSchema, recipientCommand("p1_abc"), "command").payload,
    ).toEqual({
      agentId: "p1_abc",
    });
    expect(parseContract(ClientCommandSchema, recipientCommand(null), "command").payload).toEqual({
      agentId: null,
    });
    expect(() => parseContract(ClientCommandSchema, recipientCommand(""), "command")).toThrow(
      "String must not be blank",
    );
  });

  test("the agents trait carries each committed request's delivery", () => {
    const agents = parseAgentsTrait({
      ...NO_AGENTS,
      messaging: true,
      agents: [{ id: "p1_abc", name: "Claude Code" }],
      recipient: "p1_abc",
      deliveries: {
        "selection-1": { state: "sent", agent: "Claude Code", at: "2026-11-09T10:00:00+00:00" },
        "selection-2": {
          state: "failed",
          agent: "Claude Code",
          at: "2026-11-09T10:00:01+00:00",
          error: "Emit failed: HTTP 503 Service Unavailable",
        },
        "selection-3": { state: "waiting" },
      },
    });

    expect(agents.deliveries["selection-2"]?.error).toBe(
      "Emit failed: HTTP 503 Service Unavailable",
    );
    expect(() =>
      parseAgentsTrait({ ...NO_AGENTS, deliveries: { "selection-1": { state: "lost" } } }),
    ).toThrow('received "lost"');
  });

  test("the agents trait carries marimo's pair prompt within its bound", () => {
    const prompt = "Pair with me on this running marimo notebook.\n\nURL: http://127.0.0.1:2718";

    expect(parseAgentsTrait({ ...NO_AGENTS, messaging: true, pair: prompt }).pair).toBe(prompt);
    expect(() => parseAgentsTrait({ ...NO_AGENTS, pair: "x".repeat(2001) })).toThrow(
      "Invalid length",
    );
  });
});

function readFixture(file: string): Record<string, TransportRecord> {
  const value: Record<string, TransportRecord> = JSON.parse(
    readFileSync(new URL(`./${file}`, import.meta.url), "utf8"),
  );
  return value;
}

function parseSelectionFixture(overrides: Partial<Selection>) {
  return parseContract(SelectionSchema, selectionFixture(overrides), "selection");
}

function selectionCommand(type: string, payload: TransportRecord) {
  return {
    protocol: "marimo-lens.command",
    version: WIDGET_TRANSPORT_VERSION,
    requestId: "request-1",
    type,
    payload,
  };
}

function recipientCommand(agentId: string | null) {
  return {
    protocol: "marimo-lens.command",
    version: WIDGET_TRANSPORT_VERSION,
    requestId: "request-1",
    type: "agent.choose",
    payload: { agentId },
  };
}

function parsePut(status: "pending" | "available", imageAction: "clear" | "replace") {
  const selection =
    status === "pending" ? selectionFixture({ snapshot: { status } }) : selectionFixture();
  return parseContract(
    PutSelectionCommandSchema,
    {
      protocol: "marimo-lens.command",
      version: WIDGET_TRANSPORT_VERSION,
      requestId: "request-1",
      type: "selection.put",
      payload: { selection, imageAction, expectedRevision: 0, commit: false },
    },
    "command",
  );
}
