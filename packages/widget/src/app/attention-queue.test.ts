import type { AttentionEvent } from "@marimo-lens/protocol";

import { WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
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
