import type { Selection, SelectionAnchor } from "@marimo-lens/protocol";
import type { ReactNode } from "react";

import { isAgentMark } from "@marimo-lens/protocol";
import { props as styleProps } from "@stylexjs/stylex";
import { useState } from "react";

import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { anchorToViewport, currentAnchor, translateAnchor, visiblePart } from "@/selection/anchor";
import { markColor } from "@/selection/mark-color";
import { useSelectionHighlight } from "@/selection/selection-highlight";
import { useScrollAttachment } from "@/selection/use-scroll-attachment";
import { ui } from "@/styles/primitives";
import { AgentIcon } from "@/ui/components/agent-icon";

import type { AdjustmentSlot } from "../adjustment";

import { usePointerAdjustment } from "../adjustment";
import { RESIZE_HANDLES, ResizeHandleButton } from "../resize-handle";
import { markerStyles } from "./styles";

type MarkerProps = AdjustmentSlot & {
  selection: Selection;
  output: HTMLElement;
  viewportRevision: number;
  current: boolean;
  busy: boolean;
  capturing: boolean;
  interactionEnabled: boolean;
  /** How far the region's label shifts right to clear other labels. */
  labelShift?: number;
  onActivate: (selection: Selection) => void;
  onEditNote: (selection: Selection, motion: "animate" | "instant") => void;
  onReposition: (selection: Selection, anchor: SelectionAnchor) => void;
};

/**
 * Draw a selection's marker where its anchor shows. A region draws the part of
 * it inside its output, and a point shows while it is inside its output.
 */
export function SelectionMarker(props: MarkerProps) {
  const { selection, output, viewportRevision } = props;
  const dom = useNotebookDom();
  const [preview, setPreview] = useState<SelectionAnchor | null>(null);
  const attachment = useScrollAttachment(dom, output, selection.anchor, viewportRevision);
  const placed = anchorToViewport(output, preview ?? selection.anchor, attachment);
  const viewport = visiblePart(output, placed, attachment);
  if (!viewport) {
    return null;
  }

  const anchor = selection.anchor;
  if (anchor.kind === "point" || viewport.kind === "point") {
    return (
      <MarkerButton
        {...props}
        style={anchor.kind === "point" ? anchorStyle(viewport) : undefined}
        onPreview={setPreview}
      />
    );
  }
  return (
    <RectMarkerFrame
      {...props}
      clipped={viewport !== placed}
      rect={rectOf(currentAnchor(output, anchor), anchor)}
      style={anchorStyle(viewport)}
      onPreview={setPreview}
    >
      <MarkerButton {...props} onPreview={setPreview} />
    </RectMarkerFrame>
  );
}

function RectMarkerFrame({
  selection,
  rect,
  output,
  current,
  busy,
  interactionEnabled,
  clipped,
  style,
  onPreview,
  onReposition,
  registerAdjustment,
  releaseAdjustment,
  children,
}: MarkerProps & {
  clipped: boolean;
  rect: Extract<SelectionAnchor, { kind: "rect" }>;
  style: React.CSSProperties;
  onPreview: (anchor: SelectionAnchor | null) => void;
  children: ReactNode;
}) {
  return (
    <div
      {...styleProps(markerStyles.rectContainer, busy && markerStyles.busy)}
      data-marimo-lens-rect-marker
      data-current={current ? "true" : "false"}
      data-busy={busy ? "true" : "false"}
      style={{ ...markColor(selection.author), ...style }}
    >
      {children}
      {/* Handles sit on the region's corners, so a clipped region hides them. */}
      {current && interactionEnabled && !clipped && movable(selection)
        ? RESIZE_HANDLES.map((handle) => (
            <ResizeHandleButton
              key={handle}
              selection={selection}
              anchor={rect}
              output={output}
              handle={handle}
              disabled={busy}
              onPreview={onPreview}
              onCommit={(anchor) => onReposition(selection, anchor)}
              registerAdjustment={registerAdjustment}
              releaseAdjustment={releaseAdjustment}
            />
          ))
        : null}
    </div>
  );
}

function MarkerButton({
  style,
  onPreview,
  ...props
}: MarkerProps & {
  style?: React.CSSProperties;
  onPreview: (anchor: SelectionAnchor | null) => void;
}) {
  const { selection, output, current, busy, capturing, interactionEnabled } = props;
  const kind = selection.anchor.kind;
  const { highlighted, handlers: highlightHandlers } = useSelectionHighlight(selection.id);
  const emphasis = highlighted || current;
  // An agent's mark moves only through the agent, and code lines follow the
  // code, so a press on either opens the note.
  const adjustable = movable(selection);
  const agent = isAgentMark(selection);
  const moved = (offset: { x: number; y: number }) =>
    translateAnchor(output, currentAnchor(output, selection.anchor), offset.x, offset.y);
  // A press without movement opens the note, a drag past 4 pixels activates
  // the selection and previews the new anchor, and release commits it.
  const { endsPress, handlers } = usePointerAdjustment({
    threshold: 4,
    registerAdjustment: props.registerAdjustment,
    releaseAdjustment: props.releaseAdjustment,
    preview: (offset) => onPreview(offset && moved(offset)),
    onDragStart: () => props.onActivate(selection),
    onRelease: (offset) =>
      offset
        ? props.onReposition(selection, moved(offset))
        : props.onEditNote(selection, "animate"),
  });
  return (
    <button
      {...markerButtonProps(props, emphasis)}
      {...highlightHandlers}
      data-kind={kind}
      data-current={String(current)}
      data-busy={String(busy)}
      data-capturing={String(capturing)}
      data-marimo-lens-selection-cluster={selection.id}
      data-marimo-lens-selection-id={selection.id}
      style={{ ...markColor(selection.author), ...style }}
      type="button"
      disabled={busy || !interactionEnabled}
      aria-current={current ? "true" : undefined}
      aria-label={
        agent
          ? `Mark ${selection.label} by ${selection.author.name}. Open its note.`
          : `${current ? "Current selection" : "Activate selection"} ${selection.label}. ${
              adjustable ? "Drag to adjust." : "Open its note."
            }`
      }
      onClick={(event) => {
        if (!adjustable || !endsPress(event)) {
          props.onEditNote(selection, event.detail === 0 ? "instant" : "animate");
        }
      }}
      {...(adjustable ? handlers : {})}
    >
      {kind === "point" ? (
        <span
          {...styleProps(
            markerStyles.pointDot,
            props.labelShift ? markerStyles.pointDotShift(props.labelShift) : null,
          )}
          aria-hidden="true"
        />
      ) : null}
      <span {...markerLabelProps(props, emphasis)}>
        {agent ? (
          <AgentIcon
            name={selection.author.name}
            {...styleProps(markerStyles.agentIcon)}
            size={12}
          />
        ) : null}
        {selection.label}
      </span>
    </button>
  );
}

function markerButtonProps(
  { selection, busy, capturing, interactionEnabled, labelShift }: MarkerProps,
  emphasis: boolean,
) {
  const point = selection.anchor.kind === "point";
  return styleProps(
    ui.interactive,
    markerStyles.marker,
    point ? markerStyles.point : markerStyles.rect,
    point && labelShift ? markerStyles.pointShift(labelShift) : null,
    // An agent's region leaves its output usable, and a code frame its code:
    // only the label opens the note.
    !point && (isAgentMark(selection) || onCode(selection)) && markerStyles.rectPassThrough,
    onCode(selection) && markerStyles.codeRect,
    !emphasis && !isAgentMark(selection) && markerStyles.quiet,
    emphasis && (point ? markerStyles.pointCurrent : markerStyles.rectCurrent),
    busy && point && markerStyles.busy,
    capturing && markerStyles.capturing,
    !interactionEnabled && markerStyles.markerBlocked,
  );
}

function markerLabelProps({ selection, labelShift }: MarkerProps, emphasis: boolean) {
  const rect = selection.anchor.kind === "rect";
  return styleProps(
    markerStyles.label,
    rect && (isAgentMark(selection) || onCode(selection)) && markerStyles.rectLabelInteractive,
    rect && markerStyles.rectLabel,
    rect && onCode(selection) && markerStyles.codeLabel,
    rect && !emphasis && !isAgentMark(selection) && markerStyles.quiet,
    rect && emphasis && markerStyles.rectLabelCurrent,
    rect && labelShift ? markerStyles.rectLabelShift(labelShift) : null,
  );
}

function onCode(selection: Selection): boolean {
  return selection.target.kind === "code";
}

/** Whether a person can drag or resize the marker: their own, and not on code. */
function movable(selection: Selection): boolean {
  return !isAgentMark(selection) && !onCode(selection);
}

export function anchorStyle(anchor: ReturnType<typeof anchorToViewport>): React.CSSProperties {
  if (anchor.kind === "point") {
    return { left: anchor.x, top: anchor.y };
  }
  return { left: anchor.x, top: anchor.y, width: anchor.width, height: anchor.height };
}

function rectOf(
  anchor: SelectionAnchor,
  fallback: Extract<SelectionAnchor, { kind: "rect" }>,
): Extract<SelectionAnchor, { kind: "rect" }> {
  return anchor.kind === "rect" ? anchor : fallback;
}
