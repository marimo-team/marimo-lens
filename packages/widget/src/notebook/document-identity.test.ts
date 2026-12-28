import type { SelectionTarget } from "@marimo-lens/protocol";

import { parseSelectionTarget } from "@marimo-lens/protocol";
import { afterEach, describe, expect, test } from "vite-plus/test";

import {
  bindViewIdentity,
  documentIdentity,
  documentTargetFields,
  targetBelongsToDocument,
} from "./document-identity";
import cases from "./document-identity.cases.json";

const releases: Array<() => void> = [];

afterEach(() => {
  for (const release of releases.splice(0)) {
    release();
  }
  history.replaceState(null, "", "/");
});

test("a departing view leaves its successor's keys on the current page", () => {
  const first = bindViewIdentity(document, { viewKey: "report", sourceKey: "sales.py" });
  const documentId = documentIdentity(document);
  const next = { viewKey: "summary", hostPage: true, pick: ".chart", root: null } as const;
  releases.push(bindViewIdentity(document, next));
  first();
  history.replaceState(null, "", "/summary?period=month");

  expect(documentTargetFields(document)).toStrictEqual({
    documentId,
    documentPath: "/summary",
    viewKey: "summary",
    hostPage: true,
  });
});

// The Python rule, `document_shows()`, answers the same cases.
describe("the targets a document shows", () => {
  test.each(cases)("$name: $shown", ({ document: page, target, shown }) => {
    history.replaceState(null, "", page.documentPath);
    releases.push(bindViewIdentity(document, page));

    expect(targetBelongsToDocument(asTarget(target), document)).toBe(shown);
  });
});

function asTarget({ documentId, ...target }: { documentId?: string }): SelectionTarget {
  const named = { cellIds: ["cell-1"], sources: [], domSelector: "#revenue", ...target };
  if (documentId === undefined) {
    return parseSelectionTarget(named);
  }
  return parseSelectionTarget({
    ...named,
    documentId: documentId === "here" ? documentIdentity(document) : documentId,
  });
}
