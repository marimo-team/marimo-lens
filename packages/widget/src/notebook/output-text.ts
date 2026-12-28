import { composedParent, descendantElements, isElement, isShadowRoot } from "@/notebook/open-tree";
import { isHTMLElement, isVisible } from "@/notebook/target-surface";

const NON_CONTENT = new Set(["noscript", "script", "style", "template"]);

/**
 * For each of `texts`, the elements of `output`, in its light DOM and open
 * shadow trees, that show it most closely: the innermost visible elements
 * that show all its words, in any order, in any case, and with any text
 * between them, narrowed to those that show exactly it when any do.
 * `"West 114"` finds the table row that shows West, 303, and 114.
 */
function elementsShowingEach(
  output: Element,
  texts: ReadonlyArray<string>,
): Array<Array<HTMLElement>> {
  return matchesOfEach(output, texts).map((matches, index) => {
    const innermost = innermostMatches(output, matches).filter((match) => !holdsRecords(match));
    const query = compactText(texts[index]).toLowerCase();
    const exact = innermost.filter(
      (match) => compactText(shownText(match)).toLowerCase() === query,
    );
    return exact.length > 0 ? exact : innermost;
  });
}

/** The elements of `output` that show `text` most closely. See `elementsShowingEach`. */
export function elementsShowing(output: Element, text: string): Array<HTMLElement> {
  return elementsShowingEach(output, [text])[0];
}

/**
 * For each of `texts`, the first elements up from the text nodes of `output`
 * that show all its words. One walk over the text nodes serves every text.
 * From each text node that holds a text's first word, the search climbs only
 * as far as the first element that shows all its words, and stops at an
 * element an earlier climb passed, so it reads the text of a few small
 * elements rather than of every element in the output.
 */
function matchesOfEach(output: Element, texts: ReadonlyArray<string>): Array<Set<HTMLElement>> {
  const words = texts.map((text) => text.toLowerCase().split(/\s+/).filter(Boolean));
  const found = texts.map(() => new Set<HTMLElement>());
  const checked = texts.map(() => new Set<Element>());
  for (const node of textNodes(output)) {
    const data = node.data.toLowerCase();
    for (const [index, query] of words.entries()) {
      if (query.length === 0 || !data.includes(query[0])) {
        continue;
      }
      const seen = checked[index];
      for (let current = parentOf(node); current; current = composedParent(current)) {
        if (seen.has(current)) {
          break;
        }
        seen.add(current);
        if (isHTMLElement(current) && showsAll(shownText(current).toLowerCase(), query)) {
          found[index].add(current);
          break;
        }
        if (current === output) {
          break;
        }
      }
    }
  }
  return found;
}

function innermostMatches(output: Element, matches: ReadonlySet<HTMLElement>): Array<HTMLElement> {
  const enclosing = new Set<Element>();
  for (const match of matches) {
    for (let parent = composedParent(match); parent && parent !== output;) {
      if (enclosing.has(parent)) {
        break;
      }
      enclosing.add(parent);
      parent = composedParent(parent);
    }
  }
  return [...matches].filter((match) => !enclosing.has(match) && isVisible(match));
}

/**
 * Whether `text` shows in `output` only with its words spread over several
 * records, such as table rows, so no one record shows them all.
 */
export function showsOnlyAcrossRecords(output: Element, text: string): boolean {
  const innermost = innermostMatches(output, matchesOfEach(output, [text])[0]);
  return innermost.length > 0 && innermost.every(holdsRecords);
}

/**
 * Whether `element` holds a list of records: a repeated item that itself
 * holds repeated items, as a table body holds rows of cells. A text mark
 * lands on one record, such as a row, a list item, or a card, so words that
 * meet only in a list of records name no one place.
 */
function holdsRecords(element: Element): boolean {
  const visit = (root: Node): boolean => {
    for (const child of descendantElements(root)) {
      if (child.shadowRoot && visit(child.shadowRoot)) {
        return true;
      }
      if (isRepeatedItem(child) && holdsRepeated(child)) {
        return true;
      }
    }
    return false;
  };
  return visit(element) || (element.shadowRoot !== null && visit(element.shadowRoot));
}

function holdsRepeated(element: Element): boolean {
  for (const child of descendantElements(element)) {
    if (isRepeatedItem(child)) {
      return true;
    }
  }
  return false;
}

/**
 * The elements of `output` with tag `tag` whose text, without whitespace,
 * is `text`, found from the text nodes that hold its start.
 */
export function elementsWithText(output: Element, tag: string, text: string): Array<Element> {
  const query = compactText(text);
  const head = text.trim().split(/\s+/)[0];
  if (!query || head === undefined) {
    return [];
  }
  const found = new Set<Element>();
  for (const node of textNodes(output)) {
    if (!node.data.includes(head)) {
      continue;
    }
    for (let current = parentOf(node); current; current = composedParent(current)) {
      if (current.localName === tag) {
        if (showsText(current, query)) {
          found.add(current);
        }
        break;
      }
      if (current === output) {
        break;
      }
    }
  }
  return [...found];
}

/**
 * For each of `texts`, the one element of `output` that shows it, or null
 * when none or several do.
 */
export function findEachText(
  output: Element,
  texts: ReadonlyArray<string>,
): Array<HTMLElement | null> {
  return elementsShowingEach(output, texts).map(([match, ...others]) =>
    match && others.length === 0 ? match : null,
  );
}

/**
 * The text a person sees in an element, in its light DOM and open shadow
 * tree, with separate text runs, such as table cells, joined by one space.
 * Text in a closed menu or a hidden element stays out. With `limit`, reading
 * stops once the text is longer, so a caller that only needs to know that a
 * large output is long does not read it all.
 */
export function shownText(element: Element, limit = Number.POSITIVE_INFINITY): string {
  return readText(element, isDrawn, limit);
}

/**
 * Whether `element` shows `text`, given without whitespace. Text that shows
 * only at times, as under the pointer, can be in a recorded text and hidden
 * now, so the element's whole text counts too.
 */
export function showsText(element: Element, text: string): boolean {
  return (
    compactText(shownText(element)) === text || compactText(readText(element, () => true)) === text
  );
}

function readText(
  element: Element,
  drawn: (element: Element) => boolean,
  limit = Number.POSITIVE_INFINITY,
): string {
  const runs: Array<string> = [];
  let length = 0;
  const visit = (node: Node, visible: boolean) => {
    for (let child = node.firstChild; child && length <= limit; child = child.nextSibling) {
      if (isText(child)) {
        const run = visible ? normalizeText(child.data) : "";
        if (run) {
          runs.push(run);
          length += run.length + 1;
        }
      } else if (isElement(child) && !NON_CONTENT.has(child.localName) && drawn(child)) {
        read(child);
      }
    }
  };
  const read = (current: Element) => {
    // A hidden element can hold visible ones, so only its own text stays out.
    const visible = drawn !== isDrawn || isUnhidden(current);
    if (current.shadowRoot) {
      visit(current.shadowRoot, visible);
    }
    visit(current, visible);
  };
  read(element);
  return runs.join(" ");
}

/** Whether the browser lays `element` out, which nothing inside a closed `details` is. */
function isDrawn(element: Element): boolean {
  return element.checkVisibility();
}

function isUnhidden(element: Element): boolean {
  return element.checkVisibility({ visibilityProperty: true });
}

/** `value` with each whitespace run as one space and no space at its ends. */
export function normalizeText(value: string): string {
  return value.replaceAll(/\s+/g, " ").trim();
}

/**
 * The text nodes under `root`, in its light DOM and open shadow trees,
 * outside scripts, styles, and templates. The walker runs without a filter
 * callback, so the browser walks natively and only matching text costs
 * script time.
 */
function* textNodes(root: Element | ShadowRoot): Generator<Text> {
  const walker = root.ownerDocument.createTreeWalker(
    root,
    NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
  );
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (isText(node)) {
      const parent = node.parentElement;
      if (!parent || !NON_CONTENT.has(parent.localName)) {
        yield node;
      }
    } else if (isElement(node) && node.shadowRoot) {
      yield* textNodes(node.shadowRoot);
    }
  }
}

function isText(node: Node): node is Text {
  return node.nodeType === node.TEXT_NODE;
}

/** The element a text node sits in, or the host of the shadow root it sits in. */
function parentOf(node: Text): Element | null {
  const root = node.getRootNode();
  return node.parentElement ?? (isShadowRoot(root) ? root.host : null);
}

function showsAll(shown: string, words: ReadonlyArray<string>): boolean {
  return words.every((word) => shown.includes(word));
}

/**
 * The text of the nearest repeated item around `element` that shows more
 * than it, such as its table row, list item, or card, when that text is at
 * most `limit` characters.
 */
export function itemText(element: Element, output: Element, limit: number): string | undefined {
  const own = shownText(element);
  for (
    let current = composedParent(element);
    current && current !== output;
    current = composedParent(current)
  ) {
    const text = shownText(current, limit);
    if (text.length > limit) {
      return undefined;
    }
    if (text !== own && isRepeatedItem(current)) {
      return text;
    }
  }
  return undefined;
}

/** Whether `element` is one of several siblings of its kind, as rows and cards are. */
function isRepeatedItem(element: Element): boolean {
  const root = element.getRootNode();
  const siblings = (element.parentElement ?? (isShadowRoot(root) ? root : null))?.children;
  if (!siblings) {
    return false;
  }
  let alike = 0;
  for (const sibling of siblings) {
    if (elementKind(sibling) === elementKind(element)) {
      alike += 1;
    }
  }
  return alike > 1;
}

/** Text with its whitespace removed, so it matches across cells and markup. */
export function compactText(value: string): string {
  return value.replaceAll(/\s+/g, "");
}

function elementKind(node: Element) {
  return `${node.localName}.${node.getAttribute("class") ?? ""}`;
}
