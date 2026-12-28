import { isShadowRoot } from "@/notebook/open-tree";

type Tree = Document | ShadowRoot;

/**
 * Show a crosshair over the element the pointer is on, in its document and in
 * the open shadow trees around it. The rule sits in a stylesheet those trees
 * adopt, so it changes no node: an inline cursor on the page's elements would
 * wake every observer of the page, Lens's own included, on each move.
 */
export function selectionCursor(ownerDocument: Document): (element: Element | null) => void {
  let sheet: CSSStyleSheet | null = null;
  let adopted: ReadonlyArray<Tree> = [];
  return (element) => {
    const trees = element?.isConnected ? treesAround(element) : [];
    if (trees.length === adopted.length && trees.every((tree, index) => tree === adopted[index])) {
      return;
    }
    sheet ??= crosshair(ownerDocument);
    if (!sheet) {
      return;
    }
    const rule = sheet;
    for (const tree of adopted) {
      tree.adoptedStyleSheets = tree.adoptedStyleSheets.filter((other) => other !== rule);
    }
    for (const tree of trees) {
      tree.adoptedStyleSheets = [...tree.adoptedStyleSheets, rule];
    }
    adopted = trees;
  };
}

/** The rule, or null in a browser that adopts no stylesheet. */
function crosshair(ownerDocument: Document): CSSStyleSheet | null {
  const view = ownerDocument.defaultView;
  if (!view || !("adoptedStyleSheets" in ownerDocument)) {
    return null;
  }
  const sheet = new view.CSSStyleSheet();
  sheet.replaceSync(":hover { cursor: crosshair !important; }");
  return sheet;
}

function treesAround(element: Element): Array<Tree> {
  const trees: Array<Tree> = [];
  for (let current: Element | null = element; current;) {
    const root = current.getRootNode();
    trees.push(isShadowRoot(root) ? root : current.ownerDocument);
    current = isShadowRoot(root) ? root.host : null;
  }
  return trees;
}
