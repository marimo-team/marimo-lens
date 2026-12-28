import { test } from "vite-plus/test";

import { expectComplete, expectReachable, expectViolation, readModel } from "../check-model";

const model = await readModel("JournalRead", import.meta.url);

test("a stable path reads its current file", () => expectComplete(model));

test("a read can return the file that replaced its initial sample", () =>
  expectReachable(
    model,
    String.raw`phase = "returned" /\ sampled = <<"A", 1>> /\ result = <<"B", 1>>`,
  ));

test("a subsequent stable read returns the replacement's lines", () =>
  expectReachable(
    model,
    String.raw`phase = "returned" /\ sampled = <<"B", 1>> /\ stable /\ result = <<"B", 1>>`,
  ));

test("a stable read after an in-place rewrite returns the rewritten lines", () =>
  expectReachable(
    model,
    String.raw`phase = "returned" /\ sampled = <<"A", 2>> /\ stable /\ result = <<"A", 2>>`,
  ));

test("a replacement can share the previous file's size and modification time", () =>
  expectViolation(model, "IdentifyFile", "NamedRecord", [
    "Open",
    "Replace",
    "Read",
    "Begin",
    "Stat",
  ]));

test("a file swap can associate the opened file's lines with the path's earlier file", () =>
  expectViolation(model, "KeyOpenedFile", "NamedRecord", [
    "Begin",
    "Replace",
    "Open",
    "Read",
    "Begin",
    "Stat",
  ]));

test("an in-place rewrite can keep the file's identity and size", () =>
  expectViolation(model, "CompareLastLine", "NamedRecord", ["Read", "Rewrite", "Begin", "Stat"]));
