import { OUTPUT_ATTRIBUTE, PART_ATTRIBUTE, PartIdentitySchema } from "@marimo-lens/protocol";
import { safeParse } from "valibot";

import { composedParent } from "@/notebook/open-tree";

/** The authored output and part a mark sits on, as a selection carries them. */
export interface PartIdentity {
  output?: string;
  part?: string;
}

/**
 * Return the authored identities of what `element` renders: the nearest
 * `data-marimo-lens-output` value on it or its ancestors up to and including
 * the target root `root`, and the nearest `data-marimo-lens-part` value at or
 * below that output element. A part outside the nearest output belongs to
 * another scope and is ignored. A blank or over-long value names nothing and
 * hides any enclosing one, so a malformed annotation never borrows its
 * container's identity, and a malformed output also drops the part inside
 * it, which would lose its scope. An element outside `root` has neither.
 */
export function partIdentity(element: Element, root: HTMLElement): PartIdentity {
  let part: string | null | undefined;
  let output: string | null | undefined;
  for (let current: Element | null = element; current; current = composedParent(current)) {
    if (output === undefined) {
      if (part === undefined && current.hasAttribute(PART_ATTRIBUTE)) {
        part = authored(current, PART_ATTRIBUTE);
      }
      if (current.hasAttribute(OUTPUT_ATTRIBUTE)) {
        output = authored(current, OUTPUT_ATTRIBUTE);
      }
    }
    if (current === root) {
      const identity: PartIdentity = {};
      if (output) {
        identity.output = output;
      }
      if (part && output !== null) {
        identity.part = part;
      }
      return identity;
    }
  }
  return {};
}

function authored(element: Element, attribute: string): string | null {
  const parsed = safeParse(PartIdentitySchema, element.getAttribute(attribute)?.trim());
  return parsed.success ? parsed.output : null;
}
