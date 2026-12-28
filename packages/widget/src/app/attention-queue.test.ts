import type { AttentionEvent } from "@marimo-lens/protocol";

import { WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import fc from "fast-check";
import { act } from "react";
import { expect, test } from "vite-plus/test";

import { modelWidget } from "@/testing/model-widget";

const header = { protocol: "marimo-lens.event", version: WIDGET_TRANSPORT_VERSION } as const;
const trail: AttentionEvent = {
  ...header,
  type: "attention.reveal",
  payload: {
    id: "tour",
    steps: [
      {
        address: {
          kind: "selection",
          selectionId: "selection-1",
          revision: 5,
          label: "S1",
          target: { kind: "notebook", cellIds: ["cell-1"] },
        },
      },
    ],
  },
};
const activity: AttentionEvent = {
  ...header,
  type: "attention.activity.start",
  payload: { activityId: "work", address: { kind: "cell", cellId: "cell-1" } },
};
const stopTrail: AttentionEvent = {
  ...header,
  type: "attention.trail.stop",
  payload: { trailId: "tour" },
};

function announcement(widget: ReturnType<typeof modelWidget>) {
  return widget.root.querySelector("[data-marimo-lens-target-attention-status]")?.textContent;
}

test("stopping a trail waiting for its selection presents the queued cell activity", () => {
  const widget = modelWidget();
  try {
    act(() => {
      widget.emit(trail);
      widget.emit(activity);
    });
    expect(announcement(widget)).toBe("");
    widget.emit(stopTrail);
    expect(announcement(widget)).toBe("Working in cell cell-1.");
    expect(widget.state.revision).toBe(4);
  } finally {
    widget.close();
  }
});

type Event = "trail" | "activity" | "stop trail" | "stop activity" | "publish";
type Start = "trail" | "activity";
type AttentionModel = { revision: number; pending: Array<Start>; showing: Set<Start> };

const stopActivity: AttentionEvent = {
  ...header,
  type: "attention.activity.stop",
  payload: { activityId: "work" },
};
const events = { trail, activity, "stop trail": stopTrail, "stop activity": stopActivity };

function attentionCommand(
  event: Event,
): fc.Command<AttentionModel, ReturnType<typeof modelWidget>> {
  return {
    toString: () => event,
    check(model) {
      return event !== "publish" || model.revision === 4;
    },
    run(model, widget) {
      if (event === "publish") {
        widget.publish({ ...widget.state, revision: 5 });
        model.revision = 5;
      } else {
        widget.emit(events[event]);
        if (event === "trail" || event === "activity") {
          model.pending.push(event);
        } else {
          const stopped = event === "stop trail" ? "trail" : "activity";
          model.pending = model.pending.filter((item) => item !== stopped);
          model.showing.delete(stopped);
        }
      }
      while (model.pending.length && (model.revision === 5 || model.pending[0] === "activity")) {
        model.showing.add(model.pending.shift()!);
      }
      const announced = model.showing.has("trail")
        ? "Revealed selection S1."
        : model.showing.has("activity")
          ? "Working in cell cell-1."
          : "";
      expect(announcement(widget)).toBe(announced);
      expect(widget.state.revision).toBe(model.revision);
    },
  };
}

test("attention follows message order, cancellation and the delivered selection revision", () => {
  const event = fc.constantFrom<Event>(
    "trail",
    "activity",
    "stop trail",
    "stop activity",
    "publish",
  );
  const commands = fc.commands([event.map(attentionCommand)], { maxCommands: 15, size: "large" });
  fc.assert(
    fc.property(commands, (steps) => {
      const widget = modelWidget();
      try {
        const model: AttentionModel = { revision: 4, showing: new Set(), pending: [] };
        fc.modelRun(() => ({ model, real: widget }), steps);
      } finally {
        widget.close();
      }
    }),
    { seed: 29_125, numRuns: process.env.LENS_MODEL_DEEP ? 250 : 24 },
  );
}, 60_000);
