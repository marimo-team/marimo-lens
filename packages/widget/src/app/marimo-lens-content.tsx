import { useCallback, useState } from "react";

import type { LensDependencies } from "@/app/use-lens-controller";
import type { TargetAttentionPresentation } from "@/transient/target-attention";

import { defaultDependencies, useLensController } from "@/app/use-lens-controller";
import { LensContext } from "@/context/lens-context";
import { LensDock } from "@/dock/lens-dock";
import { noticeLine } from "@/dock/notice-line";
import { NotebookReceipts } from "@/receipts/notebook-receipts";
import { ReplyAnnouncement } from "@/receipts/receipt-card";
import { SelectionNoteEditor } from "@/selection/components/selection-note-editor";
import { SelectionOverlay } from "@/selection/components/selection-overlay";
import { SelectionHighlight } from "@/selection/selection-highlight";
import {
  TargetAttentionAnnouncement,
  TargetAttentionFallback,
  TargetAttentionIndicator,
  projectTargetAttentionSurface,
} from "@/transient/target-attention-indicator";
import { TrailControls } from "@/transient/trail-controls";
import { LensPortal } from "@/ui/components/lens-portal";
import { LensStatus } from "@/ui/components/lens-status";

export function MarimoLensContent({
  dependencies = defaultDependencies,
}: {
  dependencies?: LensDependencies;
}) {
  const lens = useLensController(dependencies);
  const { state } = lens.context;
  const { presentation } = lens.attention;
  const surface = useAttentionSurface(presentation, lens.dom.window);
  const trailControls =
    presentation?.trail && !state.sheetOpen && !lens.note ? (
      <TrailControls trail={presentation.trail} />
    ) : null;
  const { selectionActions, dispatch, note } = lens;
  // The live region reads each announcement. The dock's line about a sent
  // request, a failed delivery included, or about the wait for the kernel
  // changes with no announcement, so the region reads that line.
  const line = noticeLine(state);
  const follows = state.notice ? state.notice.kind === "sent" : line !== null;
  const status = line && follows ? line.text : lens.ui.announcement;

  return (
    <LensContext value={lens.context}>
      <LensPortal css={lens.css}>
        <SelectionHighlight>
          <LensDock
            notice={
              surface.fallback ? (
                <TargetAttentionFallback {...surface.fallback} controls={trailControls} />
              ) : null
            }
          />

          <SelectionOverlay
            targets={state.targets}
            currentSelectionId={state.currentSelectionId}
            shownMarkId={state.shownMarkId}
            workflow={lens.ui.workflow}
            busySelectionIds={state.busySelectionIds}
            drawings={lens.ui.drawings}
            registerAdjustment={lens.adjustment.registerAdjustment}
            releaseAdjustment={lens.adjustment.releaseAdjustment}
            onActivate={(selection) => selectionActions.activateSelection(selection.id)}
            onEditNote={(selection, motion) => selectionActions.openNote(selection.id, motion)}
            onReposition={selectionActions.repositionSelection}
          />
        </SelectionHighlight>
        <TargetAttentionIndicator
          view={surface.view}
          onLabelMeasure={surface.measureLabel}
          controls={trailControls}
        />

        {note ? (
          <SelectionNoteEditor
            key={note.selection.id}
            note={note}
            saving={state.busySelectionIds.has(note.selection.id)}
            waiting={lens.waiting && state.busySelectionIds.has(note.selection.id)}
            onWrite={(text) =>
              dispatch({ type: "writeNote", selection: note.selection, note: text })
            }
            onSave={(text) => selectionActions.saveNote(note.selection, text, note.drawn)}
            onLeave={lens.leaveNote}
            onDelete={() => selectionActions.deleteSelection(note.selection)}
            onAcknowledge={() => {
              dispatch({ type: "closeNote" });
              selectionActions.acknowledgeMark(note.selection);
            }}
          />
        ) : null}

        <LensStatus message={status} />
        <ReplyAnnouncement />
        <TargetAttentionAnnouncement presentation={presentation} />
      </LensPortal>
      <NotebookReceipts css={lens.css} />
    </LensContext>
  );
}

/**
 * Place target attention beside its target, or in the dock when the label
 * does not fit. The label reports its measured size once it renders.
 */
function useAttentionSurface(
  presentation: TargetAttentionPresentation | null,
  ownerWindow: Window,
) {
  const [label, setLabel] = useState<{
    sequence: number;
    height: number;
    maxWidth: number;
  } | null>(null);
  const measureLabel = useCallback(
    (sequence: number, measurement: { height: number; maxWidth: number }) => {
      setLabel((current) =>
        current?.sequence === sequence &&
        current.height === measurement.height &&
        current.maxWidth === measurement.maxWidth
          ? current
          : { sequence, ...measurement },
      );
    },
    [],
  );
  const surface = projectTargetAttentionSurface(
    presentation,
    ownerWindow,
    label !== null && label.sequence === presentation?.sequence ? label : undefined,
  );
  return { ...surface, measureLabel };
}
