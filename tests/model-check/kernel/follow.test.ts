import { test } from "vite-plus/test";

import { expectComplete, expectReachable, expectViolation, readModel } from "../check-model";

const model = await readModel("Follow", import.meta.url);

test("the current stream owns the followed document", () => expectComplete(model));

test("the active stream can report a lost connection", () =>
  expectReachable(model, String.raw`active = "old" /\ document = "lost"`));

test("a replacement can deliver its snapshot during the old stream's stop", () =>
  expectReachable(model, String.raw`active = "ready" /\ stopping /\ callback = "entered"`));

test("the previous stream can clear the replacement's snapshot without the ownership check", () =>
  expectViolation(model, "GuardStream", "CurrentDocument", [
    "StartLost",
    "Unfollow",
    "Follow",
    "Reset",
    "DeliverLost",
  ]));
