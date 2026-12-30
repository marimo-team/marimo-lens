import type { CodeSelectionTarget, TargetInfo } from "@marimo-lens/protocol";
import type { GenericSchema } from "valibot";

import {
  boundedUtf16,
  MEDIA_ATTRIBUTE,
  TargetInfoSchema,
  RENDER_SOURCE_ATTRIBUTE,
  SOURCE_INPUTS_ATTRIBUTE,
  TARGET_LABEL_ATTRIBUTE,
  TARGET_DETAIL_ATTRIBUTE,
} from "@marimo-lens/protocol";
import { safeParse } from "valibot";

import type { NotebookSurface } from "@/notebook/notebook-surface";
import type { TargetSurface } from "@/notebook/target-surface";

import { normalizeText } from "@/notebook/output-text";
import { referencedSources } from "@/notebook/projection-sources";

/** What a person reads for a cell without a name. The target holds its ID. */
export const UNNAMED_CELL = "Unnamed cell";

function readInfo(element: Element): TargetInfo | null {
  const label = element.getAttribute(TARGET_LABEL_ATTRIBUTE)?.trim();
  if (!label) {
    return null;
  }
  const detail = element.getAttribute(TARGET_DETAIL_ATTRIBUTE)?.trim();
  const info: TargetInfo = { label: boundedUtf16(label, 256) };
  if (detail) {
    info.detail = boundedUtf16(detail, 512);
  }
  return info;
}

/** Labels are presentation only; target identity and notebook authority stay separate. */
export function targetInfo(
  target: Pick<TargetSurface, "target" | "element">,
  notebook: NotebookSurface,
): TargetInfo {
  if (target.target.kind === "code") {
    return codeInfo(target.target, target.element, notebook);
  }
  const info = targetPresentation(target, notebook);
  const renderSource = readJson(
    target.element,
    RENDER_SOURCE_ATTRIBUTE,
    TargetInfoSchema.entries.renderSource,
  );
  if (renderSource) {
    info.renderSource = renderSource;
  }
  const media = readJson(target.element, MEDIA_ATTRIBUTE, TargetInfoSchema.entries.media);
  if (media) {
    info.media = media;
  }
  return info;
}

function readJson<T>(
  element: Element,
  attribute: string,
  schema: GenericSchema<unknown, T>,
): T | null {
  const value = element.getAttribute(attribute);
  if (!value || value.length > 4096) {
    return null;
  }
  try {
    const result = safeParse(schema, JSON.parse(value));
    return result.success ? result.output : null;
  } catch {
    // Malformed descriptive evidence is omitted, and the target stays selectable.
    return null;
  }
}

// An element that names what it shows. A control's accessible name says what
// it does, such as a tree viewer's "Collapse root", so it labels no output.
const LABELLED = `[aria-label]:not(${[
  "a[href]",
  "button",
  "input",
  "select",
  "summary",
  "textarea",
  ...[
    "button",
    "checkbox",
    "link",
    "menuitem",
    "option",
    "slider",
    "switch",
    "tab",
    "treeitem",
  ].map((role) => `[role='${role}']`),
].join(", ")})`;

function targetPresentation(
  target: Pick<TargetSurface, "target" | "element">,
  notebook: NotebookSurface,
): TargetInfo {
  const explicit = readInfo(target.element);
  if (explicit?.detail) {
    return explicit;
  }
  const hosts = target.element.hasAttribute(SOURCE_INPUTS_ATTRIBUTE)
    ? (referencedSources(target.element) ?? [])
    : Array.from(target.element.querySelectorAll(`[${TARGET_LABEL_ATTRIBUTE}]`));
  const labels = new Set<string>();
  const details = new Set<string>();
  for (const host of hosts) {
    const info = readInfo(host);
    if (info) {
      labels.add(info.label);
      if (info.detail) {
        details.add(info.detail);
      }
    }
  }
  if (labels.size) {
    const sourceLabels = boundedUtf16([...labels].join(" · "), 512);
    const info: TargetInfo = { label: explicit?.label ?? boundedUtf16(sourceLabels, 256) };
    if (explicit) {
      info.detail = sourceLabels;
    } else if (details.size) {
      info.detail = boundedUtf16([...details].join(" · "), 512);
    }
    return info;
  }
  if (explicit) {
    return explicit;
  }
  const selectors =
    target.target.kind === "dom"
      ? target.target.sources.flatMap((source) => (source.selector ? [source.selector] : []))
      : [];
  const headingSelector = "h1, h2, h3, h4, h5, h6, [role='heading']";
  const heading = target.element.matches(headingSelector)
    ? target.element
    : target.element.querySelector(headingSelector);
  const labelled = target.element.matches(LABELLED)
    ? target.element
    : target.element.querySelector(LABELLED);
  // An output-less cell surface is editor chrome, whose labels name controls.
  const descriptive = notebook.outputlessCell(target.element)
    ? undefined
    : normalizeText(heading?.textContent ?? labelled?.getAttribute("aria-label") ?? "");
  const { cellIds } = target.target;
  const names = cellIds.flatMap(
    (cellId) => notebook.cellName(target.element.ownerDocument, cellId) ?? [],
  );
  const cells = names.length > 0 ? names.join(", ") : cellIds.length > 0 ? UNNAMED_CELL : undefined;
  const info: TargetInfo = {
    label: boundedUtf16(
      selectors.join(" · ") || descriptive || cells || target.element.localName,
      256,
    ),
  };
  if (names.length > 0 && cells && info.label !== cells) {
    info.detail = boundedUtf16(cells, 512);
  }
  return info;
}

/**
 * Name the code a code target selects: "Lines 3 to 5 of net_sales" or "Code of
 * an unnamed cell".
 */
function codeInfo(
  target: CodeSelectionTarget,
  element: HTMLElement,
  notebook: NotebookSurface,
): TargetInfo {
  const cellId = target.cellIds[0];
  const cell = notebook.cellName(element.ownerDocument, cellId) ?? "an unnamed cell";
  const { lines } = target;
  const label = !lines
    ? `Code of ${cell}`
    : lines.start === lines.end
      ? `Line ${lines.start} of ${cell}`
      : `Lines ${lines.start} to ${lines.end} of ${cell}`;
  return { label: boundedUtf16(label, 256) };
}
