import type { AnyModel } from "@anywidget/types";
import type {
  Agents,
  CellNames,
  ClientCommand,
  LensRequest,
  LensState,
  RecordKeeping,
  TransportValue,
} from "@marimo-lens/protocol";

import { NO_AGENTS } from "@marimo-lens/protocol";
import { act } from "react";

import type { LensWidgetModel } from "@/anywidget/transport";

import { outputFixture, selectionFixture } from "@/testing/fixtures";
import { render } from "@/widget";

const unavailable = () => Promise.reject(new Error("No nested widgets in this notebook"));

/** The traits besides the selection state that a test sets. */
type Traits = {
  _agents: Agents;
  _cell_names: CellNames;
  _requests: Array<LensRequest>;
  _record: RecordKeeping;
};

/** Deliver kernel traits and custom messages independently to a mounted Lens. */
export function modelWidget(initial: Partial<Traits> = {}) {
  const selection = selectionFixture({ note: "", opening: "e-opening-1" });
  const output = outputFixture("cell-1", new DOMRect(30, 200, 400, 200));
  Object.assign(output, {
    scrollIntoView: () => {},
    setPointerCapture: () => {},
    hasPointerCapture: () => false,
    releasePointerCapture: () => {},
  });
  Object.defineProperty(document, "elementsFromPoint", {
    configurable: true,
    value: () => [output],
  });
  let state: LensState = {
    revision: 4,
    selections: [selection],
    currentSelectionId: selection.id,
    nextLabel: "S2",
  };
  const traits = new Map<string, unknown>([
    ["_display", { schema: "marimo-lens.display/1", lens: "model-lens" }],
    ["_selector", null],
    ["_css", ""],
    ["_requests", []],
    ["_record", { keeps: "session" }],
    ["_cell_names", {}],
    ["_agents", NO_AGENTS],
    ...Object.entries(initial),
  ]);
  const commands: Array<ClientCommand> = [];
  const delivery = { fails: false };
  const listeners = new Set<Parameters<LensWidgetModel["on"]>[1]>();
  const updates = new Map<string, Set<Parameters<AnyModel["on"]>[1]>>();
  const send: LensWidgetModel["send"] = (message) => {
    if (message.protocol !== "marimo-lens.command") {
      return undefined;
    }
    if (delivery.fails) {
      return Promise.reject(new TypeError("Failed to fetch"));
    }
    commands.push(message);
    return undefined;
  };
  // marimo's model answers a send with a promise, which AnyWidget's type leaves out.
  const model: AnyModel = Object.assign<Omit<AnyModel, "send">, Pick<LensWidgetModel, "send">>(
    {
      get: (key) => (key === "_state" ? state : traits.get(key)),
      on: (name, listener) => {
        if (name === "msg:custom") {
          listeners.add(listener);
        }
        if (name.startsWith("change:")) {
          updates.set(name, (updates.get(name) ?? new Set()).add(listener));
        }
      },
      off: (name, listener) => {
        if (!listener) {
          return;
        }
        if (name === "msg:custom") {
          listeners.delete(listener);
        }
        updates.get(name ?? "")?.delete(listener);
      },
      set: () => {},
      save_changes: () => {},
      widget_manager: { get_model: unavailable },
    },
    { send },
  );
  output.dataset.marimoLensOutputCellId = "cell-1";
  const el = document.createElement("div");
  document.body.append(el);
  let cleanup: () => void;
  act(() => {
    const unmount = render({
      el,
      model,
      signal: new AbortController().signal,
      host: { getWidget: unavailable, getModel: unavailable },
      experimental: { invoke: unavailable },
    });
    if (!unmount || "then" in unmount) {
      throw new Error("Expected synchronous Lens mount");
    }
    cleanup = () => {
      void unmount();
    };
  });
  const changed = (name: string) =>
    act(() => {
      for (const update of updates.get(`change:${name}`) ?? []) {
        update();
      }
    });
  const root = document.querySelector("[data-marimo-lens-portal]")?.shadowRoot;
  if (!root) {
    throw new Error("Expected the Lens portal");
  }
  return {
    selection,
    output,
    commands,
    /** Set `fails` to refuse messages as marimo does when its server is unreachable. */
    delivery,
    root,
    get state() {
      return state;
    },
    publish(next: LensState) {
      state = next;
      changed("_state");
    },
    /** Replace a trait besides the selection state. */
    set<Name extends keyof Traits>(name: Name, value: Traits[Name]) {
      traits.set(name, value);
      changed(name);
    },
    emit(message: TransportValue) {
      act(() => {
        for (const listener of listeners) {
          listener(message, []);
        }
      });
    },
    close() {
      act(cleanup);
      el.remove();
      output.remove();
    },
  };
}
