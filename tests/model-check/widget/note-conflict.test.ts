import { test } from "vite-plus/test";

import { expectComplete, expectReachable, expectViolation, readModel } from "../check-model";

const model = await readModel("NoteConflict", import.meta.url);
/** The model without the comparison, searching past the overwrite it allows. */
const uncompared = {
  ...model,
  config: model.config
    .replace("CheckSeen = TRUE", "CheckSeen = FALSE")
    .replace("INVARIANT NoBlindOverwrite\n", ""),
};

test("Done keeps the draft and commits over only the note it showed", () => expectComplete(model));

test("a retry after an unrelated write saves the draft", () =>
  expectReachable(
    model,
    String.raw`phase = "saved" /\ attempt = 2 /\ writes = {"other"} /\ note = "mine"`,
  ));

test("another view's note stops the retry and the editor keeps the draft", () =>
  expectReachable(
    model,
    String.raw`phase = "error" /\ attempt = 1 /\ visible >= replyRevision /\ replyRevision > 0
               /\ ~accepted /\ editor = "open" /\ draft = "mine" /\ shownNote = "theirs"`,
  ));

test("Done again replaces another view's note once the editor showed it", () =>
  expectReachable(
    model,
    String.raw`clicks = 2 /\ phase = "saved" /\ note = "mine" /\ "note" \in writes`,
  ));

test("a resolve and reopen in one trait leave the editor open with the draft", () =>
  expectReachable(model, String.raw`editor = "open" /\ shownOpening = 2 /\ draft = "mine"`));

test("remounting the editor for a new note discards the draft", () =>
  expectViolation(model, "KeepDraft", "DraftKept", ["Type", "OtherNote", "Publish"]));

test("sending without comparing the shown note overwrites another view's note", () =>
  expectViolation(model, "CheckSeen", "NoBlindOverwrite", [
    "Done",
    "OtherNote",
    "Publish",
    "Send",
    "Handle",
  ]));

test("without the comparison a conflict retry overwrites another view's note", () =>
  expectReachable(uncompared, String.raw`blind /\ attempt = 2 /\ writes = {"note"}`));

test("without the comparison a conflict retry commits to the reopened request", () =>
  expectReachable(
    uncompared,
    String.raw`blind /\ attempt = 2 /\ writes = {"resolve"} /\ opening = 2`,
  ));
