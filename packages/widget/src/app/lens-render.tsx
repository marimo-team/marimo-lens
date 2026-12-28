import type { Render } from "@anywidget/types";
import type { ComponentType } from "react";

import { createRender, useModel } from "@anywidget/react";

import { LensErrorBoundary } from "@/app/lens-error-boundary";
import { LensViewOwner } from "@/app/lens-view-owner";

declare global {
  interface Window {
    // marimo sets this in static exports, which render saved widget state without a kernel.
    __MARIMO_STATIC__?: unknown;
  }
}

function MarimoLens({ Content }: { Content: ComponentType }) {
  const { lens } = useModel<{ _display: { lens: string } }>().get("_display");
  return (
    <LensViewOwner lensId={lens}>
      <LensErrorBoundary>
        <Content />
      </LensErrorBoundary>
    </LensViewOwner>
  );
}

export function createLensRender(Content: ComponentType): Render {
  const render = createRender(() => <MarimoLens Content={Content} />);
  return (props) =>
    props.el.ownerDocument.defaultView?.__MARIMO_STATIC__ ? undefined : render(props);
}
