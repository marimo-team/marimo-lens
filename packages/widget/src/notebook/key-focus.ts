import { isElement } from "@/notebook/open-tree";

const TEXT_FIELD =
  'textarea, input:not([type="button"], [type="checkbox"], [type="color"], [type="file"], ' +
  '[type="image"], [type="radio"], [type="range"], [type="reset"], [type="submit"])';

/** The innermost element a key goes to, across open shadow roots. */
export function keyTarget(event: KeyboardEvent): Element | null {
  return event.composedPath().find(isElement) ?? null;
}

/**
 * Whether a press of a letter with Option or Alt puts a character where the
 * focus is, which a shortcut must leave alone. macOS types one for each
 * Option and letter, such as `ł` or `¬`. Other systems type none, and then
 * `key` stays the plain letter of `code`.
 */
export function takesKeyAsText(event: KeyboardEvent): boolean {
  const element = keyTarget(event);
  if (!element || !takesText(element)) {
    return false;
  }
  const platform = element.ownerDocument.defaultView?.navigator.platform ?? "";
  return /^(Mac|iPhone|iPad)/.test(platform) || `Key${event.key.toUpperCase()}` !== event.code;
}

function takesText(element: Element): boolean {
  if (element.matches(TEXT_FIELD)) {
    return true;
  }
  const editable = element.closest("[contenteditable]");
  if (editable) {
    return editable.getAttribute("contenteditable") !== "false";
  }
  // A custom element that keeps its shadow tree closed can hold the field.
  return element.localName.includes("-") && element.shadowRoot === null;
}
