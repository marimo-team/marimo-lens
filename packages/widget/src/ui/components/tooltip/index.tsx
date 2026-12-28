import type { FocusEvent, KeyboardEvent as ReactKeyboardEvent, ReactNode } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { useNotebookDom } from "@/notebook/notebook-dom-context";

import { styles } from "./styles";

// marimo's tooltip opens after 400 ms, and opens at once while the pointer
// moves on to the next trigger within 300 ms.
const SHOW_DELAY_MS = 400;
const SKIP_DELAY_MS = 300;
const SIDE_OFFSET = 4;
// Clear of the dock's own border and shadow.
const BLOCK_OFFSET = 10;
const EDGE = 8;

// Whether a tooltip closed less than SKIP_DELAY_MS ago, so the next opens at once.
let warm = false;
let cooling: ReturnType<typeof setTimeout> | undefined;
// Closes the tooltip shown last. One tooltip shows at a time, so the pointer's
// replaces the focused control's.
let closeShown: () => void = () => {};

/**
 * Where a tooltip sits: `side` to the left of its trigger, or below it when
 * the viewport has no room on the left, and `block` above a trigger in the
 * lower half of the viewport and below one in the upper half, as the dock's
 * controls take it.
 */
export type TooltipPlacement = "side" | "block";

/**
 * A tooltip for one trigger, styled like marimo's own. The bubble renders in
 * the Lens root with fixed positioning, so a scrolling sheet never clips it.
 * It opens after a pause under the pointer or on keyboard focus. A press hides
 * it until the pointer or the focus leaves, so it never covers what the press
 * opens. Escape hides it and does nothing else, unless `passEscape` says that
 * the text tells what Escape does.
 *
 * A screen reader reads a control's description when the focus arrives, before
 * the bubble opens. A control whose name leaves out something the tooltip says
 * gives it in its own description.
 */
export function useTooltip(
  text: ReactNode,
  placement: TooltipPlacement = "side",
  passEscape = false,
) {
  const element = useRef<HTMLElement | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const pressed = useRef(false);
  const [place, setPlace] = useState<{ anchor: DOMRect; host: Element } | null>(null);
  const shown = text ? place : null;
  const host = shown?.host;
  useEffect(() => () => clearTimeout(timer.current), []);

  const open = () => {
    const node = element.current;
    if (node && text && !pressed.current) {
      closeShown();
      closeShown = () => setPlace(null);
      setPlace(placeOf(node));
    }
  };
  const enter = () => {
    clearTimeout(timer.current);
    if (warm) {
      open();
    } else {
      timer.current = setTimeout(open, SHOW_DELAY_MS);
    }
  };
  const press = () => {
    clearTimeout(timer.current);
    pressed.current = true;
    setPlace(null);
  };
  const leave = () => {
    clearTimeout(timer.current);
    pressed.current = false;
    if (shown) {
      warm = true;
      clearTimeout(cooling);
      cooling = setTimeout(() => {
        warm = false;
      }, SKIP_DELAY_MS);
    }
    setPlace(null);
  };
  useEffect(() => {
    const node = element.current;
    const view = node?.ownerDocument.defaultView;
    if (!host || !node || !view) {
      return undefined;
    }
    // The window hears Escape before Lens handles it. A field or a dialog of
    // the notebook keeps its Escape while the pointer rests on the trigger.
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") {
        return;
      }
      const path = event.composedPath();
      if (!passEscape && (path.includes(host) || path[0] === node.ownerDocument.body)) {
        event.preventDefault();
        event.stopPropagation();
      }
      setPlace(null);
    };
    const onScroll = () => setPlace(placeOf(node));
    view.addEventListener("keydown", onKeyDown, true);
    view.addEventListener("scroll", onScroll, true);
    return () => {
      view.removeEventListener("keydown", onKeyDown, true);
      view.removeEventListener("scroll", onScroll, true);
    };
  }, [host, passEscape]);
  return {
    anchor: {
      ref: (node: HTMLElement | null) => {
        element.current = node;
      },
      onPointerEnter: enter,
      onPointerDown: press,
      onPointerLeave: leave,
      onFocus: (event: FocusEvent<HTMLElement>) => {
        if (event.currentTarget.matches(":focus-visible")) {
          enter();
        }
      },
      onKeyDownCapture: (event: ReactKeyboardEvent) => {
        if (event.key === "Enter" || event.key === " ") {
          press();
        }
      },
      onBlur: leave,
    },
    tooltip: shown ? (
      <Bubble anchor={shown.anchor} host={shown.host} placement={placement}>
        {text}
      </Bubble>
    ) : null,
  };
}

/** Where `trigger` is now, and the Lens root its bubble renders in. */
function placeOf(trigger: HTMLElement) {
  return {
    anchor: trigger.getBoundingClientRect(),
    host: trigger.closest("[data-marimo-lens-root]") ?? trigger.ownerDocument.body,
  };
}

function Bubble({
  anchor,
  host,
  placement,
  children,
}: {
  anchor: DOMRect;
  host: Element;
  placement: TooltipPlacement;
  children: ReactNode;
}) {
  const bubble = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ top: number; left: number } | null>(null);
  const pane = useNotebookDom().viewportBounds();
  useLayoutEffect(() => {
    const node = bubble.current;
    if (!node) {
      return;
    }
    const { width, height } = node.getBoundingClientRect();
    const side = anchor.left - SIDE_OFFSET - width;
    const beside = placement === "side" && side >= pane.left + EDGE;
    const centered = anchor.left + (anchor.width - width) / 2;
    const above = anchor.top + anchor.height / 2 > (pane.top + pane.bottom) / 2;
    const offset = placement === "block" ? BLOCK_OFFSET : SIDE_OFFSET;
    const top = beside
      ? anchor.top + (anchor.height - height) / 2
      : above
        ? anchor.top - offset - height
        : anchor.bottom + offset;
    setPlace({
      top: Math.max(pane.top + EDGE, Math.min(top, pane.bottom - EDGE - height)),
      left: beside
        ? side
        : Math.max(pane.left + EDGE, Math.min(centered, pane.right - EDGE - width)),
    });
  }, [anchor, placement, pane.left, pane.right, pane.top, pane.bottom]);
  return createPortal(
    <div
      ref={bubble}
      {...styleProps(
        styles.bubble,
        styles.sized(Math.max(0, pane.width - 2 * EDGE)),
        place ? styles.placed(place.top, place.left) : styles.measuring,
      )}
      role="tooltip"
      data-marimo-lens-tooltip
    >
      {children}
    </div>,
    host,
  );
}
