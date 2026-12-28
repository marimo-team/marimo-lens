import type { AnyModel, RenderProps } from "@anywidget/types";
import type {
  Agents,
  CellNames,
  LensRequest,
  LensState,
  RecordKeeping,
  TargetSelector,
} from "@marimo-lens/protocol";

import { createRender } from "@anywidget/react";
import { NO_AGENTS } from "@marimo-lens/protocol";
import { act } from "react";
import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { useLensModel } from "@/anywidget/model";
import { createLensRender } from "@/app/lens-render";
import { chatFixture, repliedFixture } from "@/testing/fixtures";

function ModelProbe() {
  const model = useLensModel(window);
  return <output data-css={model.css} data-selector={model.selector ?? ""} />;
}

const renderProbe = createRender(ModelProbe);

function RevisionProbe() {
  const { state, requests, record } = useLensModel(window);
  return (
    <output
      data-state={state.revision}
      data-requests={requests.map(({ id }) => id).join(" ")}
      data-record={record.keeps}
    />
  );
}

const renderLens = createLensRender(RevisionProbe);
type RenderCleanup = Exclude<Awaited<ReturnType<typeof renderProbe>>, void>;

const unavailable = () => Promise.reject(new Error("Unavailable in this fixture"));

afterEach(() => {
  document.body.replaceChildren();
  vi.clearAllMocks();
});

describe("Lens model", () => {
  test("reads portal styles from anywidget's native CSS trait", () => {
    const container = document.createElement("div");
    document.body.append(container);
    const { model, off } = fakeModel();

    const cleanup = mountProbe(container, model);

    try {
      expect(container.querySelector("output")?.dataset.css).toBe(".marimo_lens { color: blue; }");
      expect(container.querySelector("output")?.dataset.selector).toBe("[data-feedback-target]");
      off.mockClear();
    } finally {
      act(() => {
        void cleanup();
      });
    }
    expect(off).toHaveBeenCalledWith("msg:custom", expect.any(Function));
  });

  test("keeps the last accepted traits through a value that fails to parse", () => {
    const warning = vi.spyOn(console, "warn").mockImplementation(() => {});
    const container = document.createElement("div");
    document.body.append(container);
    const { model, update } = fakeModel();
    const cleanup = mountProbe(container, model, renderLens);
    const output = () => container.querySelector("output");

    try {
      act(() => update("_state", { revision: "invalid" }));
      act(() => update("_requests", { requests: "none" }));
      act(() => update("_record", { keeps: "nowhere" }));
      expect(output()?.dataset.state).toBe("0");
      expect(output()?.dataset.requests).toBe("");
      expect(output()?.dataset.record).toBe("notebook");
      expect(warning).toHaveBeenCalledTimes(3);

      act(() => update("_state", { ...lensState, revision: 2 }));
      act(() => update("_requests", [repliedFixture(), chatFixture()]));
      act(() => update("_record", { keeps: "session" }));
      expect(output()?.dataset.state).toBe("2");
      expect(output()?.dataset.requests).toBe("selection-1 chat-1");
      expect(output()?.dataset.record).toBe("session");
    } finally {
      act(() => {
        void cleanup();
      });
      warning.mockRestore();
    }
  });
});

function mountProbe(
  container: HTMLElement,
  model: AnyModel,
  render: typeof renderProbe = renderProbe,
): RenderCleanup {
  const props = {
    model,
    el: container,
    signal: new AbortController().signal,
    host: { getWidget: unavailable, getModel: unavailable },
    experimental: { invoke: unavailable },
  } satisfies RenderProps;
  const rendered = Array<ReturnType<typeof renderProbe>>();
  act(() => {
    rendered.push(render(props));
  });
  const cleanup = rendered[0];
  if (!cleanup || "then" in cleanup) {
    throw new Error("Expected synchronous widget cleanup");
  }
  return cleanup;
}

const lensState: LensState = {
  revision: 0,
  nextLabel: "S1",
  currentSelectionId: null,
  selections: [],
};

// Partial records stand in for trait values that fail their contract.
type TraitValue =
  | Agents
  | LensState
  | Array<LensRequest>
  | RecordKeeping
  | CellNames
  | TargetSelector
  | { revision: number | string }
  | { schema: string; lens: string }
  | { requests: string }
  | { keeps: string };

function fakeModel() {
  const values = new Map<string, TraitValue>([
    ["_display", { schema: "marimo-lens.display/1", lens: "lens-1" }],
    ["_state", lensState],
    ["_requests", []],
    ["_record", { keeps: "notebook", path: "__marimo__/lens/sales.py.jsonl" }],
    ["_cell_names", {}],
    ["_agents", NO_AGENTS],
    ["_css", ".marimo_lens { color: blue; }"],
    ["_selector", "[data-feedback-target]" satisfies TargetSelector],
  ]);
  const listeners = new Map<string, Set<() => void>>();
  const off = vi.fn<(name: string, callback: () => void) => void>(
    (name: string, callback: () => void) => {
      listeners.get(name)?.delete(callback);
    },
  );
  const model = {
    get: (key) => values.get(key),
    set: (key, value) => values.set(key, value),
    on: vi.fn<(name: string, callback: () => void) => void>(
      (name: string, callback: () => void) => {
        const callbacks = listeners.get(name) ?? new Set();
        callbacks.add(callback);
        listeners.set(name, callbacks);
      },
    ),
    off,
    save_changes: vi.fn<AnyModel["save_changes"]>(),
    send: vi.fn<AnyModel["send"]>(),
    widget_manager: { get_model: unavailable },
  } satisfies AnyModel;
  const update = (key: string, value: TraitValue) => {
    values.set(key, value);
    for (const callback of listeners.get(`change:${key}`) ?? []) {
      callback();
    }
  };
  return { model, off, update };
}
