import { test } from "vite-plus/test";

import { expectComplete, expectReachable, expectViolation, readModel } from "../check-model";

const model = await readModel("Reconnect", import.meta.url);

test("edit lines follow the host forward across a reconnect and a restart", () =>
  expectComplete(model));

test("a read during the loss can run ahead of the Reset the stream built at ready", () =>
  expectReachable(
    model,
    String.raw`link = "live" /\ dropped /\ reset[2] < held[2] /\ Len(lines) = 1`,
  ));

test("a Reset newer than the read records the rest of the gap", () =>
  expectReachable(
    model,
    String.raw`link = "live" /\ dropped /\ Len(lines) = 2 /\ lines[2] = <<lines[1][2], reset>>`,
  ));

test("a read of the restarted notebook can still run ahead of its Reset", () =>
  expectReachable(
    model,
    String.raw`link = "ready" /\ ahead /\ held[1] = 1 /\ reset[1] = 1 /\ reset[2] < held[2]`,
  ));

test("a Reset older than the read writes a line that reverts the host", () =>
  expectViolation(model, "GuardOlder", "Forward", [
    "Drop",
    "Ready",
    "Change",
    "Snap",
    "TakeRead",
    "TakeReset",
  ]));

test("a read from before a restart outranks every version the restarted notebook reaches", () =>
  expectViolation(model, "GuardRestart", "CaughtUp", [
    "Drop",
    "TakeRead",
    "Forget",
    "Ready",
    "TakeReset",
  ]));

test("a failed read that ends the read's lead lets the delayed Reset revert it", () =>
  expectViolation(model, "KeepAhead", "Forward", [
    "Drop",
    "Ready",
    "Change",
    "TakeRead",
    "Fail",
    "TakeReset",
  ]));
