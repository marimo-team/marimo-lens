import { acquireLensGlobalStyles } from "@/ui/global-styles";

const DOCUMENT_STYLES = [
  'html[data-marimo-lens-armed="true"] iframe[data-marimo-lens-pointer-boundary="true"] { pointer-events: none !important; }',
  // A press held to draw a region would select text or open a callout on a touch screen.
  'html[data-marimo-lens-armed="true"] { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none; }',
  // Chrome on macOS rubber-bands the root when a scroll reaches its end. The
  // bounce moves the page in the compositor and fires no scroll event, so the
  // fixed Lens surface would leave its marks behind while the outputs move.
  "html { overscroll-behavior-y: none; }",
].join("\n");

export function createLensSurface(ownerDocument: Document) {
  const ownerWindow = ownerDocument.defaultView;
  if (!ownerWindow) {
    throw new Error("Lens requires a browser window");
  }
  const host = ownerDocument.createElement("div");
  host.setAttribute("data-marimo-lens-portal", "");
  host.setAttribute("data-marimo-lens-ui", "");
  // marimo's PNG export filter skips nodes with this class.
  host.className = "print:hidden";
  const shadow = host.attachShadow({ mode: "open" });
  const releaseStyles = acquireLensGlobalStyles(ownerDocument, DOCUMENT_STYLES);
  return {
    host,
    root: shadow,
    dispose: () => {
      releaseStyles();
      host.remove();
    },
  };
}
