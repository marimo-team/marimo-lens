import { check, parseConfig } from "tla";
import { expect, test } from "vite-plus/test";

import {
  expectComplete,
  expectFairnessRequired,
  expectLivenessViolation,
  expectReachable,
  expectViolation,
  readModel,
} from "../check-model";

const model = await readModel("Outbox", import.meta.url);

test("a reopened request waits for its own send", () => expectComplete(model));

test("the host can accept the reopened request", () =>
  expectReachable(model, String.raw`opening = "again" /\ queued = 0 /\ sent = 2`));

test("a failed send can leave the reopened request waiting", () =>
  expectReachable(model, String.raw`failed = 2 /\ queued = 2`));

test("an earlier send can consume the reopened request when it finishes", () =>
  expectViolation(model, "GuardOutcome", "ReopenRetained", ["Snapshot", "CommitReopen", "Finish"]));

test("closed-request cleanup can erase a later reopening", () =>
  expectViolation(model, "GuardCleanup", "ReopenRetained", [
    "CheckClosed",
    "Reopen",
    "CommitReopen",
    "Cleanup",
  ]));

// The worker replaces the synchronous caller that runs CheckDue and Busy.
test("the delivery worker preserves a reopened request", () =>
  expectComplete(
    { ...model, config: model.config.replace("Worker = FALSE", "Worker = TRUE") },
    { disabled: ["CheckDue", "Busy"] },
  ));

test("a synchronous caller can leave a new commit with an active flush", () =>
  expectReachable(model, String.raw`phase = "release" /\ queued = 2 /\ due /\ notice = "idle"`));

test("releasing a busy synchronous flush can strand the commit", () =>
  expectViolation(model, "DrainAtRelease", "SynchronousCommitOwned", [
    "CheckOpen",
    "CommitReopen",
    "Busy",
    "Release",
  ]));

test("an earlier outcome can leave a reopened request without a delivery", () =>
  expectLivenessViolation(model, "GuardOutcome", "CommitDelivered"));

test("closed-request cleanup can strand the reopened delivery", () =>
  expectLivenessViolation(model, "GuardCleanup", "CommitDelivered"));

test("a refused send can leave a later commit waiting forever", () =>
  expectLivenessViolation(
    { ...model, config: `${model.config}\nCONSTANT Send = FALSE` },
    "DrainAtRelease",
    "CommitDelivered",
  ));

test("a due commit can wait forever when no caller checks the deadline", () =>
  expectFairnessRequired(model, String.raw`CheckDue \/ Busy \/ Acquire`, "CommitDelivered"));

test("a commit can wait forever when a running flush stops advancing", () =>
  expectFairnessRequired(model, "AdvanceFlush", "CommitDelivered"));

test("a synchronous flush must consume its deadline even when its last send emptied the queue", async () => {
  const config = parseConfig(
    model.config.replace("DrainAtRelease = TRUE", "DrainAtRelease = FALSE"),
  );
  const { status, violation } = await check({
    source: model.source,
    config: { ...config, invariants: [], properties: [] },
  });
  expect({ status, state: violation?.trace.at(-1)?.state }).toMatchObject({
    status: "deadlock",
    state: { phase: "idle", notice: "idle", due: true, queued: 0 },
  });
});
