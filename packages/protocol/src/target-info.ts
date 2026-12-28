// Declarative metadata that any client can publish on its rendered elements.
export const TARGET_LABEL_ATTRIBUTE = "data-marimo-lens-label";
export const TARGET_DETAIL_ATTRIBUTE = "data-marimo-lens-detail";
export const SOURCE_CELL_ATTRIBUTE = "data-marimo-lens-cell-id";
export const SOURCE_SELECTOR_ATTRIBUTE = "data-marimo-lens-selector";
export const SOURCE_INPUTS_ATTRIBUTE = "data-marimo-lens-inputs";
export const RENDER_SOURCE_ATTRIBUTE = "data-marimo-lens-render-source";
export const MEDIA_ATTRIBUTE = "data-marimo-lens-media";
export const CAPTURE_CONTEXT_ATTRIBUTE = "data-marimo-lens-context";
/**
 * Names the logical output of its producing cells an element renders, such
 * as one of two charts a cell shows. Every rendering of that output carries
 * the same value, and the part identities inside it are scoped to it.
 */
export const OUTPUT_ATTRIBUTE = "data-marimo-lens-output";
/**
 * Names the logical part an element renders within its output, such as one
 * bar of a chart. Every rendering of that part carries the same value, so
 * requests made on any of them are about one part.
 */
export const PART_ATTRIBUTE = "data-marimo-lens-part";

/** The most UTF-16 code units an output or part identity holds. */
export const MAX_PART = 128;

export const TARGET_METADATA_ATTRIBUTES = [
  TARGET_LABEL_ATTRIBUTE,
  TARGET_DETAIL_ATTRIBUTE,
  SOURCE_CELL_ATTRIBUTE,
  SOURCE_SELECTOR_ATTRIBUTE,
  SOURCE_INPUTS_ATTRIBUTE,
  RENDER_SOURCE_ATTRIBUTE,
  MEDIA_ATTRIBUTE,
  CAPTURE_CONTEXT_ATTRIBUTE,
  OUTPUT_ATTRIBUTE,
  PART_ATTRIBUTE,
] as const;
