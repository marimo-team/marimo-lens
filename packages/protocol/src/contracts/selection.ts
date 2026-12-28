import type { InferInput, InferOutput } from "valibot";

import {
  array,
  check,
  intersect,
  literal,
  maxLength,
  nullable,
  object,
  optional,
  picklist,
  pipe,
  strictObject,
  transform,
  variant,
} from "valibot";

import type { TransportValue } from "./transport";

import { MAX_PART } from "../target-info";
import {
  BoundedIdentifierSchema,
  DomFieldSchema,
  DomSelectorSchema,
  NonEmptyStringSchema,
  NormalizedNumberSchema,
  PositiveIntegerSchema,
  PositiveNormalizedNumberSchema,
  RevisionSchema,
  SecondsSchema,
  SelectionImageIdSchema,
  SelectionLabelSchema,
  StoredImageEntries,
  TimestampSchema,
  UnicodeStringSchema,
  parseContract,
} from "./transport";

const DomHintBoundsSchema = pipe(
  object({
    x: NormalizedNumberSchema,
    y: NormalizedNumberSchema,
    width: NormalizedNumberSchema,
    height: NormalizedNumberSchema,
  }),
  check(
    (bounds) => bounds.x + bounds.width <= 1 && bounds.y + bounds.height <= 1,
    "DOM hint bounds extend beyond their target",
  ),
);

/**
 * The element a selection's mark sits on, such as a chart's canvas or a table
 * row: a path from the target, the element's box in target fractions at
 * anchor time, and the text it showed, which finds it again after the output
 * reorders.
 */
const AnchorFrameSchema = object({
  path: pipe(NonEmptyStringSchema, maxLength(240)),
  bounds: DomHintBoundsSchema,
  text: optional(DomFieldSchema),
});

const PointAnchorSchema = object({
  kind: literal("point"),
  x: NormalizedNumberSchema,
  y: NormalizedNumberSchema,
  frame: optional(AnchorFrameSchema),
});

const RectAnchorSchema = pipe(
  object({
    kind: literal("rect"),
    x: NormalizedNumberSchema,
    y: NormalizedNumberSchema,
    width: PositiveNormalizedNumberSchema,
    height: PositiveNormalizedNumberSchema,
    frame: optional(AnchorFrameSchema),
  }),
  check(
    (anchor) => anchor.x + anchor.width <= 1 && anchor.y + anchor.height <= 1,
    "Selection rectangle extends beyond its target",
  ),
);

export const SelectionAnchorSchema = variant("kind", [PointAnchorSchema, RectAnchorSchema]);

export const DomHintSchema = object({
  tag: pipe(NonEmptyStringSchema, maxLength(240)),
  role: optional(DomFieldSchema),
  ariaLabel: optional(DomFieldSchema),
  title: optional(DomFieldSchema),
  text: optional(DomFieldSchema),
  context: optional(DomFieldSchema),
  column: optional(DomFieldSchema),
  path: optional(DomFieldSchema),
  bounds: optional(DomHintBoundsSchema),
});

const TargetCellIdsSchema = pipe(
  array(BoundedIdentifierSchema),
  maxLength(64),
  check((cellIds) => new Set(cellIds).size === cellIds.length, "Target cell ids must be unique"),
  transform((cellIds) => [...cellIds].sort()),
);

/**
 * Text an output shows, which finds the element that shows it: an agent's
 * mark on a table row, list item, or label by what it says.
 */
const OutputTextSchema = pipe(NonEmptyStringSchema, maxLength(256));

/**
 * The stable names a host gives the logical view a document shows and the
 * notebook source it renders. They outlast a page reload, where `documentId`
 * does not, so a target shows in every document of the same view and source,
 * and in no other.
 */
/**
 * What a document's owning view says about where it shows: the view and
 * notebook source its host named, and whether a page outside marimo is that
 * host.
 */
export const ViewEntries = {
  viewKey: optional(BoundedIdentifierSchema),
  sourceKey: optional(BoundedIdentifierSchema),
  hostPage: optional(literal(true)),
};

/**
 * A cell's output, or the one element in it that shows `text`. A target
 * without a document, as an agent's mark has, shows in every document that
 * renders the cell, or every such document of the view and source it names.
 */
const NotebookSelectionTargetSchema = pipe(
  object({
    kind: literal("notebook"),
    cellIds: TargetCellIdsSchema,
    text: optional(OutputTextSchema),
    documentId: optional(BoundedIdentifierSchema),
    documentPath: optional(DomSelectorSchema),
    ...ViewEntries,
  }),
  check((target) => target.cellIds.length === 1, "Notebook targets require one cell id"),
  check(
    (target) => (target.documentId === undefined) === (target.documentPath === undefined),
    "A notebook target names its document by both id and path, or by neither",
  ),
);

const NotebookSourceSchema = strictObject({
  cellId: BoundedIdentifierSchema,
  selector: nullable(pipe(NonEmptyStringSchema, maxLength(4096))),
});

const NotebookSourcesSchema = pipe(array(NotebookSourceSchema), maxLength(64));

export type NotebookSource = InferOutput<typeof NotebookSourceSchema>;

/**
 * An element a host or `dom_selector` exposes, with the cells that produced
 * it. `domSelector` finds the element in the view the target names alone.
 */
export const DomSelectionTargetSchema = pipe(
  object({
    kind: literal("dom"),
    cellIds: TargetCellIdsSchema,
    sources: NotebookSourcesSchema,
    documentId: BoundedIdentifierSchema,
    documentPath: DomSelectorSchema,
    ...ViewEntries,
    domSelector: DomSelectorSchema,
  }),
  check(
    (target) => target.sources.every((source) => target.cellIds.includes(source.cellId)),
    "Notebook sources must belong to the target cells",
  ),
);

/** The most code text a line range keeps, in UTF-16 code units. */
export const MAX_CODE_TEXT = 4000;

/**
 * Whole lines of a cell's code, 1-based and inclusive, with the text they held
 * when selected. The text finds the lines again after edits move them.
 */
const CodeLinesSchema = pipe(
  strictObject({
    start: PositiveIntegerSchema,
    end: PositiveIntegerSchema,
    text: pipe(UnicodeStringSchema, maxLength(MAX_CODE_TEXT)),
  }),
  check((lines) => lines.end >= lines.start, "Code lines end before they start"),
  check(
    (lines) => lines.text.split("\n").length === lines.end - lines.start + 1,
    "Code text must hold one line per selected line",
  ),
);

/** A cell's code, or the line range `lines` of it. */
const CodeSelectionTargetSchema = pipe(
  object({
    kind: literal("code"),
    cellIds: TargetCellIdsSchema,
    lines: optional(CodeLinesSchema),
    documentId: BoundedIdentifierSchema,
    documentPath: DomSelectorSchema,
    ...ViewEntries,
  }),
  check((target) => target.cellIds.length === 1, "Code targets require one cell id"),
);

export type CodeLines = InferOutput<typeof CodeLinesSchema>;

export const SelectionTargetSchema = variant("kind", [
  NotebookSelectionTargetSchema,
  DomSelectionTargetSchema,
  CodeSelectionTargetSchema,
]);

const TargetSelectorSchema = nullable(DomSelectorSchema);

const AvailableSnapshotSchema = object({
  status: literal("available"),
  id: SelectionImageIdSchema,
  ...StoredImageEntries,
});

const OutdatedSnapshotSchema = object({
  status: literal("outdated"),
  id: SelectionImageIdSchema,
  ...StoredImageEntries,
});

const PendingSnapshotSchema = object({
  status: literal("pending"),
});

const FailedSnapshotSchema = object({
  status: literal("failed"),
  capturedAt: TimestampSchema,
  error: optional(pipe(UnicodeStringSchema, maxLength(500))),
});

const SelectionSnapshotSchema = variant("status", [
  PendingSnapshotSchema,
  AvailableSnapshotSchema,
  OutdatedSnapshotSchema,
  FailedSnapshotSchema,
]);

const RenderSourceSchema = strictObject({
  path: pipe(NonEmptyStringSchema, maxLength(1024)),
  line: optional(PositiveIntegerSchema),
  column: optional(PositiveIntegerSchema),
  symbol: optional(pipe(NonEmptyStringSchema, maxLength(256))),
});

/** The file a target shows part of, with an optional page and an optional time span whose end follows its start. */
const TargetMediaSchema = pipe(
  strictObject({
    path: pipe(NonEmptyStringSchema, maxLength(1024)),
    page: optional(PositiveIntegerSchema),
    start: optional(SecondsSchema),
    end: optional(SecondsSchema),
  }),
  check(
    (media) => media.start === undefined || media.end === undefined || media.end > media.start,
    "Media end must come after its start",
  ),
);

export const TargetInfoSchema = strictObject({
  label: pipe(NonEmptyStringSchema, maxLength(256)),
  detail: optional(pipe(NonEmptyStringSchema, maxLength(512))),
  renderSource: optional(RenderSourceSchema),
  media: optional(TargetMediaSchema),
});

export type TargetInfo = InferOutput<typeof TargetInfoSchema>;
export type RenderSource = InferOutput<typeof RenderSourceSchema>;
export type TargetMedia = InferOutput<typeof TargetMediaSchema>;

export function parseRenderSource(value: TransportValue): RenderSource {
  return parseContract(RenderSourceSchema, value, "Lens render source");
}

export function parseTargetMedia(value: TransportValue): TargetMedia {
  return parseContract(TargetMediaSchema, value, "Lens target media");
}

/**
 * The authored identity of the output or part a mark sits on: the nearest
 * `data-marimo-lens-output` value from the element under the mark up to the
 * target root, and the nearest `data-marimo-lens-part` value inside that
 * output. It names what the mark is about and never places the mark.
 */
export const PartIdentitySchema = pipe(NonEmptyStringSchema, maxLength(MAX_PART));

const SelectionInputObjectSchema = object({
  id: BoundedIdentifierSchema,
  label: SelectionLabelSchema,
  note: pipe(UnicodeStringSchema, maxLength(4000)),
  target: SelectionTargetSchema,
  createdAt: TimestampSchema,
  anchor: SelectionAnchorSchema,
  output: optional(PartIdentitySchema),
  part: optional(PartIdentitySchema),
  domHint: optional(DomHintSchema),
  description: TargetInfoSchema,
  snapshot: SelectionSnapshotSchema,
});

/**
 * The named mark colors. People's marks are blue, the selection blue, and
 * each agent takes one of the others.
 */
export const MARK_COLORS = ["blue", "purple", "crimson", "cyan", "grass"] as const;

export type MarkColor = (typeof MARK_COLORS)[number];

/** Who made a mark or comment, and the color their marks take. */
export const AuthorSchema = strictObject({
  kind: picklist(["person", "agent"]),
  name: pipe(NonEmptyStringSchema, maxLength(64)),
  color: picklist(MARK_COLORS),
});

export type Author = InferOutput<typeof AuthorSchema>;

/** The person who selects in the browser, in the selection blue. */
export const ANALYST: Author = { kind: "person", name: "Analyst", color: "blue" };

/** Whether a person made `selection`, so it asks the agent something. */
export function isRequest(selection: { author: Author }): boolean {
  return selection.author.kind === "person";
}

/** Whether an agent made `selection` to point at evidence. It asks nothing. */
export function isAgentMark(selection: { author: Author }): boolean {
  return selection.author.kind === "agent";
}

/**
 * The text color that reads on a fill of `color` mixed with `darken` black:
 * dark text when it contrasts more than light text.
 */
export function textOn(color: string, darken = 0): "#0f172a" | "#f8fafc" {
  const channel = (offset: number) => {
    const value = (Number.parseInt(color.slice(offset, offset + 2), 16) / 255) * (1 - darken);
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  const luminance = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
  return (luminance + 0.05) / 0.05 > 1.05 / (luminance + 0.05) ? "#0f172a" : "#f8fafc";
}

const CommentSchema = strictObject({
  id: BoundedIdentifierSchema,
  author: AuthorSchema,
  text: pipe(NonEmptyStringSchema, maxLength(4000)),
  createdAt: TimestampSchema,
});

const PreviousResolutionSchema = object({
  opening: BoundedIdentifierSchema,
  summary: optional(pipe(NonEmptyStringSchema, maxLength(240))),
});

export const SelectionInputSchema = pipe(
  SelectionInputObjectSchema,
  check(
    (selection) =>
      (selection.snapshot.status !== "available" && selection.snapshot.status !== "outdated") ||
      selection.snapshot.id === `image:${selection.id}`,
    "Snapshot id must identify its selection",
  ),
);

/** A selection as the kernel holds it, with the fields only the kernel writes. */
export const SelectionSchema = intersect([
  SelectionInputSchema,
  object({
    author: AuthorSchema,
    comments: pipe(array(CommentSchema), maxLength(32)),
    previousResolution: optional(PreviousResolutionSchema),
    /**
     * The ID of this opening of a person's request, as `Request.opening`
     * names it. Reopening the request gives it a new one. An agent's mark
     * opens no request and has none.
     */
    opening: optional(BoundedIdentifierSchema),
    /** When the analyst acknowledged an agent's mark. */
    acknowledgedAt: optional(TimestampSchema),
  }),
]);

export type PointAnchor = InferOutput<typeof PointAnchorSchema>;
export type RectAnchor = InferOutput<typeof RectAnchorSchema>;
export type AnchorFrame = InferOutput<typeof AnchorFrameSchema>;
export type SelectionAnchor = InferOutput<typeof SelectionAnchorSchema>;
export type DomHint = InferOutput<typeof DomHintSchema>;
export type DomHintBounds = InferOutput<typeof DomHintBoundsSchema>;
export type NotebookSelectionTarget = InferOutput<typeof NotebookSelectionTargetSchema>;
export type DomSelectionTarget = InferOutput<typeof DomSelectionTargetSchema>;
export type CodeSelectionTarget = InferOutput<typeof CodeSelectionTargetSchema>;
export type SelectionTarget = InferOutput<typeof SelectionTargetSchema>;
export type TargetSelector = InferOutput<typeof TargetSelectorSchema>;
export type PreviousResolution = InferOutput<typeof PreviousResolutionSchema>;
export type AvailableSnapshot = InferOutput<typeof AvailableSnapshotSchema>;
export type OutdatedSnapshot = InferOutput<typeof OutdatedSnapshotSchema>;
export type PendingSnapshot = InferOutput<typeof PendingSnapshotSchema>;
export type SelectionSnapshot = InferOutput<typeof SelectionSnapshotSchema>;
export type Comment = InferOutput<typeof CommentSchema>;
export type SelectionInput = InferOutput<typeof SelectionInputSchema>;
export type Selection = InferOutput<typeof SelectionSchema>;

export function parseSelectionTarget(
  input: InferInput<typeof SelectionTargetSchema> | TransportValue,
): SelectionTarget {
  return parseContract(SelectionTargetSchema, input, "Lens selection target");
}

export function parseTargetSelector(
  input: InferInput<typeof TargetSelectorSchema> | TransportValue,
): TargetSelector {
  return parseContract(TargetSelectorSchema, input, "Lens target selector");
}

const LensStateObjectSchema = object({
  revision: RevisionSchema,
  nextLabel: SelectionLabelSchema,
  currentSelectionId: nullable(BoundedIdentifierSchema),
  selections: pipe(array(SelectionSchema), maxLength(64)),
});

export const LensStateSchema = pipe(
  LensStateObjectSchema,
  check((state) => {
    const ids = state.selections.map((selection) => selection.id);
    const labels = state.selections.map((selection) => selection.label);
    return new Set(ids).size === ids.length && new Set(labels).size === labels.length;
  }, "Selection ids and labels must be unique"),
  check(
    (state) =>
      state.currentSelectionId === null ||
      state.selections.some((selection) => selection.id === state.currentSelectionId),
    "Current selection must identify a stored selection",
  ),
);

export type LensState = InferOutput<typeof LensStateSchema>;

export function parseLensState(
  input: InferInput<typeof LensStateSchema> | TransportValue,
): LensState {
  return parseContract(LensStateSchema, input, "Lens state");
}
