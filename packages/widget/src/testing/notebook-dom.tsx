import type { TargetSelector } from "@marimo-lens/protocol";
import type { ReactNode } from "react";

import { useEffect, useLayoutEffect, useMemo } from "react";

import type { ViewConfig } from "@/notebook/view-config";

import { marimoSurface } from "@/notebook/marimo-surface";
import { NotebookDomAdapter } from "@/notebook/notebook-dom";
import { NotebookDomProvider } from "@/notebook/notebook-dom-context";
import { WHOLE_DOCUMENT } from "@/notebook/view-config";

/**
 * Provide an adapter bounded to `view`, the whole document by default. A
 * `selector` is set while rendering, as the Lens controller sets it.
 */
export function NotebookDomTestProvider({
  children,
  ownerDocument = document,
  selector,
  view = WHOLE_DOCUMENT,
}: {
  children: ReactNode;
  ownerDocument?: Document;
  selector?: TargetSelector;
  view?: ViewConfig;
}) {
  const adapter = useMemo(
    () => new NotebookDomAdapter(ownerDocument, marimoSurface, view),
    [ownerDocument, view],
  );
  if (selector !== undefined) {
    adapter.setSelector(selector);
  }
  useLayoutEffect(() => adapter.publishSelector(), [adapter, selector]);
  useEffect(() => () => adapter.dispose(), [adapter]);
  return <NotebookDomProvider adapter={adapter}>{children}</NotebookDomProvider>;
}
