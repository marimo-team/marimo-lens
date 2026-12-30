import type { ReactNode } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { useLayoutEffect, useState } from "react";
import { createPortal } from "react-dom";

import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { rootStyles } from "@/styles/root";
import { createLensSurface } from "@/ui/lens-surface";
import { useLensTheme } from "@/ui/theme";

import { darkTheme, lightTheme, markTheme } from "../../../styles/tokens.stylex";

export function LensPortal({ children, css }: { children: ReactNode; css: string }) {
  const dom = useNotebookDom();
  const [root, setRoot] = useState<ShadowRoot | null>(null);
  const theme = useLensTheme();
  useLayoutEffect(() => {
    const surface = createLensSurface(dom.document);
    const releaseRoot = dom.registerUiRoot(surface.root);
    // oxlint-disable-next-line react/set-state-in-effect -- Children render after the surface is registered, so their layout effects measure an attached root.
    setRoot(surface.root);
    return () => {
      releaseRoot();
      surface.dispose();
    };
  }, [dom]);

  return root
    ? createPortal(
        <>
          <style>{css}</style>
          <div
            className={`marimo_lens ${
              styleProps(
                rootStyles.base,
                rootStyles.portal,
                theme === "dark" ? darkTheme : lightTheme,
                markTheme,
              ).className
            }`}
            data-marimo-lens-root
            data-marimo-lens-ui
          >
            {children}
          </div>
        </>,
        root,
      )
    : null;
}
