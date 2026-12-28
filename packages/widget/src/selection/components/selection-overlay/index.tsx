import type { Selection, SelectionAnchor } from "@marimo-lens/protocol";

import { isAgentMark } from "@marimo-lens/protocol";
import { props as styleProps } from "@stylexjs/stylex";

import type { WorkflowState } from "@/selection/state";
import type { TargetTable } from "@/selection/target-table";

import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { useViewportRevision } from "@/notebook/use-viewport-revision";
import { anchorToViewport, visiblePart } from "@/selection/anchor";
import { labelShifts } from "@/selection/label-layout";
import { previewAnchor } from "@/selection/state";
import { TargetInfoLabel } from "@/ui/components/target-info";

import type { AdjustmentSlot } from "../adjustment";

import { anchorStyle, SelectionMarker } from "../selection-marker";
import { overlayStyles } from "./styles";

type SelectionOverlayProps = AdjustmentSlot & {
  targets: TargetTable;
  currentSelectionId: string | null;
  shownMarkId: string | null;
  workflow: WorkflowState;
  busySelectionIds: ReadonlySet<string>;
  /** Selections drawn here and not sent, whose images wait with them. */
  drawings: ReadonlyArray<Selection>;
  onActivate: (selection: Selection) => void;
  onEditNote: (selection: Selection, motion: "animate" | "instant") => void;
  onReposition: (selection: Selection, anchor: SelectionAnchor) => void;
};

export function SelectionOverlay({
  targets,
  currentSelectionId,
  shownMarkId,
  workflow,
  busySelectionIds,
  drawings,
  onActivate,
  onEditNote,
  onReposition,
  registerAdjustment,
  releaseAdjustment,
}: SelectionOverlayProps) {
  const dom = useNotebookDom();
  const interactionActive = workflow.mode === "armed" || workflow.mode === "dragging";
  const viewportRevision = useViewportRevision(targets.selections.length > 0 || interactionActive);
  const candidateTarget =
    workflow.mode === "armed"
      ? workflow.activeTarget
      : workflow.mode === "dragging"
        ? workflow.target
        : null;
  const currentTarget = candidateTarget ? dom.targetFromElement(candidateTarget.element) : null;
  const activeTarget = currentTarget?.element === candidateTarget?.element ? currentTarget : null;
  const activeOutput = activeTarget?.element ?? null;
  const activeBounds = activeOutput?.getBoundingClientRect();
  const draftAnchor = previewAnchor(workflow, dom);
  // An acknowledged mark leaves the output, and shows again while the
  // analyst opens it from the dock.
  // A code selection's marker follows its lines, so it draws at their region.
  const markers = targets.selections.flatMap((selection, index) => {
    const output = targets.elements[index];
    const region = targets.regions[index];
    const hidden = selection.acknowledgedAt !== undefined && selection.id !== shownMarkId;
    const placed = region ? { ...selection, anchor: region } : selection;
    return output && !hidden ? [{ selection: placed, output }] : [];
  });
  const shifts = labelShifts(
    markers.flatMap(({ selection, output }) => {
      const viewport = visiblePart(output, anchorToViewport(output, selection.anchor));
      return viewport
        ? [{ id: selection.id, viewport, label: selection.label, agent: isAgentMark(selection) }]
        : [];
    }),
  );

  return (
    <div {...styleProps(overlayStyles.overlay)} data-marimo-lens-ui data-armed={interactionActive}>
      {workflow.mode === "armed" && activeTarget && activeBounds && (
        <TargetInfoLabel target={activeTarget} bounds={activeBounds} />
      )}
      {activeBounds ? (
        <div
          {...styleProps(overlayStyles.fixedAnchor, overlayStyles.outputHighlight)}
          data-marimo-lens-output-highlight
          style={{
            left: activeBounds.left,
            top: activeBounds.top,
            width: activeBounds.width,
            height: activeBounds.height,
          }}
          aria-hidden="true"
        />
      ) : null}
      {workflow.mode === "dragging" && draftAnchor ? (
        <AnchorPreview output={workflow.target.element} anchor={draftAnchor} />
      ) : null}
      {markers.map(({ selection, output }) => (
        <SelectionMarker
          key={selection.id}
          selection={selection}
          output={output}
          viewportRevision={viewportRevision}
          labelShift={shifts.get(selection.id)}
          current={selection.id === (isAgentMark(selection) ? shownMarkId : currentSelectionId)}
          busy={busySelectionIds.has(selection.id)}
          capturing={
            selection.snapshot.status === "pending" &&
            !drawings.some(({ id }) => id === selection.id)
          }
          interactionEnabled={workflow.mode === "idle"}
          onActivate={onActivate}
          onEditNote={onEditNote}
          onReposition={onReposition}
          registerAdjustment={registerAdjustment}
          releaseAdjustment={releaseAdjustment}
        />
      ))}
    </div>
  );
}

function AnchorPreview({ output, anchor }: { output: HTMLElement; anchor: SelectionAnchor }) {
  const viewport = anchorToViewport(output, anchor);
  return (
    <div
      {...styleProps(
        overlayStyles.fixedAnchor,
        overlayStyles.anchorPreview,
        anchor.kind === "point" ? overlayStyles.anchorPoint : overlayStyles.anchorRect,
      )}
      data-kind={anchor.kind}
      style={anchorStyle(viewport)}
      aria-hidden="true"
    />
  );
}
