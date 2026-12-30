import type { ReactNode } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { ChevronDown, GripVertical, List, MousePointer2 } from "lucide-react";
import { useId } from "react";

import { useLens } from "@/context/lens-context";
import { agentsLabel, canPair } from "@/dock/agents";
import { requestsLabel, sheetRows, waitsForPerson } from "@/dock/request-sheet/sheet-rows";
import { ui } from "@/styles/primitives";
import { AgentIcon } from "@/ui/components/agent-icon";
import { useTooltip } from "@/ui/components/tooltip";

import { dockStyles } from "./styles";
import { LENS_SELECTION_SHORTCUT, LENS_SELECTION_SHORTCUT_LABEL } from "./use-selection-shortcut";

/**
 * The expanded dock: Select, the requests button, and collapse. Every state
 * shows the same controls at the same size, so the bar keeps one width.
 * Drag the bar to move it.
 */
export function DockBar({
  onToggleSheet,
  onCollapse,
}: {
  onToggleSheet: (byPointer: boolean) => void;
  onCollapse: () => void;
}) {
  const { state, actions } = useLens();
  const { armed } = state;
  const rows = sheetRows(state);
  const label = requestsLabel(rows);
  const waiting = rows.now.some(waitsForPerson);
  const agents = agentsLabel(state.agents);
  const connected = state.agents.agents.length === 1 ? state.agents.agents[0] : undefined;
  const guidance = armed
    ? "Click or drag a target · Escape to stop"
    : `Select a target · ${LENS_SELECTION_SHORTCUT_LABEL}`;
  const guidanceId = useId();
  const select = useTooltip(guidance, "block", armed);
  return (
    <div
      {...styleProps(ui.interactive, dockStyles.surface, dockStyles.bar, dockStyles.dragHandle)}
      role="toolbar"
      tabIndex={0}
      aria-label="Lens"
      aria-describedby="ml-dock-move-help"
      data-marimo-lens-dockbar
      data-marimo-lens-dock-surface
      data-ml-dock-drag
      data-armed={armed ? "true" : "false"}
    >
      <GripVertical {...styleProps(dockStyles.grip)} size={14} aria-hidden />
      <span id={guidanceId} hidden>
        {guidance}
      </span>
      <button
        {...styleProps(
          ui.interactive,
          ui.pressable,
          dockStyles.control,
          dockStyles.select,
          armed && dockStyles.selectPressed,
        )}
        {...select.anchor}
        type="button"
        aria-pressed={armed}
        aria-keyshortcuts={
          armed
            ? `${LENS_SELECTION_SHORTCUT} ArrowUp ArrowDown Enter Escape`
            : LENS_SELECTION_SHORTCUT
        }
        data-ml-select
        disabled={state.interactionLocked}
        onClick={actions.toggleArmed}
        aria-label={armed ? "Cancel selection mode" : "Select a target"}
        aria-describedby={guidanceId}
      >
        <span {...styleProps(dockStyles.glyph)} aria-hidden="true">
          <MousePointer2
            {...styleProps(dockStyles.glyphLayer, armed && dockStyles.glyphHidden)}
            size={16}
          />
          <MousePointer2
            {...styleProps(dockStyles.glyphLayer, !armed && dockStyles.glyphHidden)}
            size={16}
            fill="currentColor"
          />
        </span>
        {armed ? "Cancel" : "Select"}
      </button>
      {select.tooltip}
      <span {...styleProps(dockStyles.separator)} aria-hidden />
      <DockIconButton
        tooltip={
          agents === null ? (
            "Requests"
          ) : (
            <>
              Requests · {connected && <AgentIcon name={connected.name} />}
              {agents}
            </>
          )
        }
        label={label === null ? "Requests" : `Requests, ${label}`}
        description={agents}
        disabled={(label === null && !canPair(state.agents)) || state.interactionLocked || armed}
        onClick={(byPointer) => onToggleSheet(byPointer)}
        expanded={state.sheetOpen}
        data-ml-list
      >
        <List size={18} aria-hidden="true" />
        {waiting && !state.sheetOpen ? (
          <span {...styleProps(dockStyles.badge)} data-marimo-lens-dock-badge aria-hidden />
        ) : null}
      </DockIconButton>
      <DockIconButton
        tooltip="Collapse Lens"
        label="Collapse Lens"
        onClick={onCollapse}
        data-ml-dock-toggle
      >
        <ChevronDown size={16} aria-hidden="true" />
      </DockIconButton>
    </div>
  );
}

/** A round dock control drawn as an icon, with a tooltip above or below the dock. */
function DockIconButton({
  tooltip: hint,
  label,
  description,
  disabled,
  onClick,
  expanded,
  children,
  ...data
}: {
  tooltip: ReactNode;
  label: string;
  /** What the control's state says beyond its name, for assistive technology. */
  description?: string | null;
  disabled?: boolean;
  /** Called with whether a pointer pressed the control. */
  onClick: (byPointer: boolean) => void;
  expanded?: boolean;
  children: ReactNode;
  [data: `data-${string}`]: boolean | string | undefined;
}) {
  const describedId = useId();
  const { anchor, tooltip } = useTooltip(hint, "block");
  return (
    <>
      {description ? (
        <span id={describedId} hidden>
          {description}
        </span>
      ) : null}
      <button
        {...styleProps(
          ui.interactive,
          ui.pressable,
          dockStyles.control,
          dockStyles.icon,
          dockStyles.hover,
          expanded && dockStyles.active,
        )}
        {...anchor}
        type="button"
        disabled={disabled}
        onClick={(event) => onClick(event.detail > 0)}
        aria-label={label}
        aria-describedby={description ? describedId : undefined}
        aria-expanded={expanded}
        aria-controls={expanded === undefined ? undefined : "marimo-lens-requests"}
        {...data}
      >
        {children}
      </button>
      {tooltip}
    </>
  );
}
