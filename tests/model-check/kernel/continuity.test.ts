import { test } from "vite-plus/test";

import { expectComplete, expectReachable, expectViolation, readModel } from "../check-model";

const model = await readModel("Continuity", import.meta.url);

test("a change the stream did not show live belongs to no request", () => expectComplete(model));

test("an agent's change can reach the request after the stream resumes", () =>
  expectReachable(model, String.raw`resumed /\ "agent" \in claimed /\ "gap" \in seen`));

test("a catch-up read during the loss records the gap before the stream resumes", () =>
  expectReachable(model, String.raw`link = "lost" /\ Len(lines) = 1 /\ lines[1] = {"gap"}`));

test("a change from the notebook file can wait across the loss and precede the gap", () =>
  expectReachable(model, String.raw`Len(lines) = 2 /\ lines[1] = {"saved"} /\ lines[2] = {"gap"}`));

test("a catch-up that ends the loss lets the next read claim a later change", () =>
  expectViolation(model, "GuardLost", "GapUnclaimed", [
    "Drop",
    "ReadNow",
    "TakeRead",
    "ReadNow",
    "TakeRead",
  ]));

test("a gap written before the waiting lines breaks host order", () =>
  expectViolation(model, "GuardSettle", "HostOrder", ["Save", "Deliver", "Drop", "Resume", "Run"]));
