import { test } from "vite-plus/test";

import {
  expectComplete,
  expectLivenessViolation,
  expectReachable,
  expectViolation,
  readModel,
} from "../check-model";

const model = await readModel("ViewChoice", import.meta.url);

test("a capture recovers from a page that left without withdrawing", () => expectComplete(model));

test("a reload whose unready was lost captures in the new page", () =>
  expectReachable(
    model,
    String.raw`page["a"] = "gone" /\ "a" \in ready /\ record.kind = "origin" /\ record.view = "b" /\ record.status = "image"`,
  ));

test("a request captures in its own page while a second tab shows it", () =>
  expectReachable(
    model,
    String.raw`page["b"] = "shown" /\ "b" \in ready /\ record.kind = "origin" /\ record.view = "a" /\ record.status = "image"`,
  ));

test("a page that went away and came back captures again", () =>
  expectReachable(
    model,
    String.raw`"a" \in away /\ page["a"] = "shown" /\ record.view = "a" /\ record.status = "image"`,
  ));

test("a frozen page can answer after its deadline", () =>
  expectReachable(
    model,
    String.raw`"a" \in unanswered /\ page["a"] = "shown" /\ reply["a"].kind = "image"`,
  ));

test("without a view, the page that answers captures once the other left one unanswered", () =>
  expectReachable(
    model,
    String.raw`"a" \in ready /\ "a" \in unanswered /\ record.kind = "any" /\ record.view = "b"`,
  ));

test("a page that left in silence keeps the name it shared ambiguous unless the kernel asks", () =>
  expectLivenessViolation(model, "GuardAsk", "Settles"));

test("a request keeps choosing a page that left without its unready", () =>
  expectLivenessViolation(model, "GuardUnanswered", "Recovers"));

test("demoting a page that announced itself during the capture demotes a live page", () =>
  expectViolation(model, "GuardHeard", "UnansweredIsSilent", [
    "Start",
    "Hide",
    "Show",
    "Announce",
    "Expire",
  ]));

test("a page that answers the kernel stays demoted without revival", () =>
  expectViolation(model, "GuardRevive", "UnansweredIsSilent", [
    "Open",
    "Announce",
    "Answer",
    "Announce",
  ]));

test("routing to the newest page leaves a live request page", () =>
  expectViolation(model, "GuardNoGuess", "NoGuess", ["Open", "Announce", "Start"]));
