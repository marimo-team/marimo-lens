import { test } from "vite-plus/test";

import { expectComplete, expectReachable, expectViolation, readModel } from "../check-model";

const model = await readModel("Opening", import.meta.url);

test("deliveries and resolutions stay with their opening", () => expectComplete(model));

test("each opening can reach a different agent of the same name", () =>
  expectReachable(model, String.raw`<<1, "a">> \in deliveries /\ <<2, "b">> \in deliveries`));

test("a reply by label can resolve the reopened request", () =>
  expectReachable(
    model,
    String.raw`\E r \in resolutions : r.opening = 2 /\ r.key = 0 /\ r.actor = "a"`,
  ));

test("a send that finishes after a reopen can land on the new opening", () =>
  expectViolation(model, "GuardCarried", "DeliveredOpening", [
    "Send",
    "ResolveElsewhere",
    "Reopen",
    "Finish",
  ]));

test("a reply to an ended opening can resolve the reopened request", () =>
  expectViolation(model, "GuardKey", "OpeningKey", [
    "Send",
    "Finish",
    "ReplyByOpening",
    "Reopen",
    "ReplyByOpening",
  ]));

test("matching the resolver's name can credit another agent of that name", () =>
  expectViolation(model, "GuardReported", "ReportedResolver", [
    "Finish",
    "ReplyByOpening",
    "Reopen",
    "Send",
    "Finish",
    "ReplyByLabel",
  ]));

test("the analyst can answer the second reply", () => expectReachable(model, "read = 2"));

test("an answer without an opening check reads a later reply", () =>
  expectViolation(model, "GuardAnswer", "AnswerReadsShown", [
    "ResolveElsewhere",
    "Show",
    "Reopen",
    "ResolveElsewhere",
    "Answer",
  ]));
