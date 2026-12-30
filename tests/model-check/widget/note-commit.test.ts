import { expect, test } from "vite-plus/test";

import {
  expectComplete,
  expectFairnessRequired,
  expectReachable,
  expectViolation,
  readModel,
} from "../check-model";

const model = await readModel("NoteCommit", import.meta.url);

// Only WaitForReply = FALSE reaches Deadline, and only NoteWithSelection = FALSE HandleCreate.
const disabled = ["Deadline", "HandleCreate"];

test("Done settles with a committed note or an error, on a request and on a drawing", () =>
  expectComplete(model, { disabled }));

test("the complete check names an action that never runs", () =>
  expect(expectComplete(model, { disabled: ["Deadline"] })).rejects.toThrow(
    /HandleCreate .* never runs/,
  ));

test("the complete check names a disabled action that runs", () =>
  expect(expectComplete(model, { disabled: [...disabled, "Close"] })).rejects.toThrow(
    /Close runs/,
  ));

test("Done can stay queued when promise continuations never run", () =>
  expectFairnessRequired(model, "Settle", "DoneSettles"));

test("Done waits as long as the kernel stays busy", () =>
  expectFairnessRequired(model, "Handle", "DoneSettles"));

test("Done waits as long as the reply is on its way", () =>
  expectFairnessRequired(model, "Answer", "DoneSettles"));

test("Done can wait forever for a lost reply without reading the state", () =>
  expectFairnessRequired(model, "Superseded", "DoneSettles"));

test("Done waits as long as the state is on its way", () =>
  expectFairnessRequired(model, "Publish", "DoneSettles"));

test("a retry saves the note", () =>
  expectReachable(model, String.raw`phase = "saved" /\ attempt = 2`));

test("a retry creates the drawing", () =>
  expectReachable(model, String.raw`phase = "saved" /\ attempt = 2 /\ drawn`));

test("a drawing is saved on its first put although its reply never arrived", () =>
  expectReachable(model, String.raw`phase = "saved" /\ drawn /\ attempt = 1 /\ losses = 1`));

test("the reply arrives before the trait", () =>
  expectReachable(model, String.raw`phase = "sync" /\ visible < replyRevision`));

test("two other writers do not exhaust the retries", () =>
  expectReachable(model, String.raw`phase = "saved" /\ attempt = 3 /\ edits = 2`));

test("inferring success after a conflict can close the editor after an unrelated write", () =>
  expectViolation(model, "ReplyAfterConflict", "SavedImpliesCommit", [
    "Save",
    "Send",
    "OtherWrite",
    "Publish",
    "Handle",
    "Reply",
    "ConflictSynced",
    "Close",
  ]));

test("a deadline reports an error for a note the kernel can still save", () =>
  expectViolation(model, "WaitForReply", "ErrorIsFinal", ["Save", "Send", "Deadline"]));

test("creating a drawing before its note leaves a request without one", () =>
  expectViolation(model, "NoteWithSelection", "NoEmptyRequest", ["HandleCreate"]));
