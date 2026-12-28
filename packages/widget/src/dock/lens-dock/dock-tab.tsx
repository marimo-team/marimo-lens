import { props as styleProps } from "@stylexjs/stylex";
import { GripVertical } from "lucide-react";

import { useLens } from "@/context/lens-context";
import { requestsLabel, sheetRows, waitsForPerson } from "@/dock/request-sheet/sheet-rows";
import { ui } from "@/styles/primitives";
import { LensLogo } from "@/ui/components/lens-logo";
import { useTooltip } from "@/ui/components/tooltip";

import { dockStyles } from "./styles";

/** The collapsed dock: a tab that opens Lens again and moves when dragged. */
export function DockTab({ onExpand }: { onExpand: () => void }) {
  const { state } = useLens();
  const rows = sheetRows(state);
  const label = requestsLabel(rows);
  const waiting = rows.now.some(waitsForPerson);
  const { anchor, tooltip } = useTooltip("Expand Lens · Drag to move", "block");
  return (
    <>
      <button
        {...styleProps(ui.interactive, dockStyles.surface, dockStyles.dragHandle, dockStyles.tab)}
        {...anchor}
        type="button"
        data-marimo-lens-dock-surface
        data-ml-dock-tab
        data-ml-dock-toggle
        data-ml-dock-drag
        aria-describedby="ml-dock-move-help"
        onClick={onExpand}
        aria-label={label === null ? "Expand Lens" : `Expand Lens, ${label}`}
      >
        <span {...styleProps(dockStyles.tabGrip)} data-ml-dock-grip aria-hidden="true">
          <GripVertical size={14} />
        </span>
        <LensLogo />
        {waiting ? (
          <span
            {...styleProps(dockStyles.badge, dockStyles.tabBadge)}
            data-marimo-lens-dock-badge
            aria-hidden="true"
          />
        ) : null}
      </button>
      {tooltip}
    </>
  );
}
