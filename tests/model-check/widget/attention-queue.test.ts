import { test } from "vite-plus/test";

import {
  expectComplete,
  expectFairnessRequired,
  expectLivenessViolation,
  expectReachable,
  expectViolation,
  readModel,
} from "../check-model";

const model = await readModel("AttentionQueue", import.meta.url);

test("a scheduled effect delivers each ready event unless it is cancelled", () =>
  expectComplete(model));

test("a cell activity waits behind a future selection", () =>
  expectReachable(
    model,
    String.raw`Len(queue) = 2 /\ queue[1].kind = "trail" /\ queue[2].kind = "activity" /\ ~scheduled`,
  ));

test("the cell activity shows before the selection trait arrives", () =>
  expectReachable(model, String.raw`showing = "activity" /\ revision = 0`));

test("the selection trail shows after its trait arrives", () =>
  expectReachable(model, String.raw`showing = "trail" /\ revision = 1`));

test("stopping the blocking trail can strand a ready activity", () =>
  expectViolation(model, "WakeOnTrailStop", "ReadyEventWillRun", [
    "ReceiveTrail",
    "ReceiveActivity",
    "Flush",
    "StopTrail",
  ]));

test("a ready activity can wait forever after its blocking trail stops", () =>
  expectLivenessViolation(model, "WakeOnTrailStop", "ReadyEventDelivered"));

test("a ready event can wait forever when React never runs the scheduled effect", () =>
  expectFairnessRequired(model, "Flush", "ReadyEventDelivered"));

test("a Trail holds the page while a delivered activity waits", () =>
  expectReachable(model, String.raw`showing = "trail" /\ work /\ watched = "delivered"`));

test("a later activity would cut a Trail short", () =>
  expectViolation(model, "KeepTrailVisible", "TrailHasPriority", [
    "ReceiveTrail",
    "ReceiveActivity",
    "Flush",
  ]));

test("closing the Trail would drop the work waiting behind it", () =>
  expectViolation(model, "ResumeWork", "WorkShowsAfterTrail", ["Flush", "StopTrail"]));
