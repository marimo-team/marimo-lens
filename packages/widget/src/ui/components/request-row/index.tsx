import type { MouseEvent, ReactNode } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { useId, useState } from "react";

import { iconButtonStyles, ui } from "@/styles/primitives";
import { listStyles } from "@/ui/components/request-row/styles";
import { useTooltip } from "@/ui/components/tooltip";
import { moveRowFocus } from "@/ui/focus";
import { formatExactTime, formatWhen } from "@/ui/relative-time";

/** Location and exact time accompany the row. The tooltip adds delivery or change details. */
function useRowTooltip(where: string | undefined, time: string | undefined, status?: string) {
  const id = useId();
  const place = [where, time === undefined ? undefined : formatExactTime(time)].filter(
    (part) => part !== undefined,
  );
  const text = [...place, status].filter(Boolean).join("\n");
  const described = place.join(", ");
  const { anchor, tooltip } = useTooltip(text);
  return {
    target: {
      ...anchor,
      "aria-describedby": described ? id : undefined,
    },
    description: described ? (
      <span id={id} hidden>
        {described}
      </span>
    ) : null,
    tooltip: text ? tooltip : null,
  };
}

function RowTime({ time, now, children }: { time?: string; now?: number; children?: ReactNode }) {
  return (
    <span {...styleProps(listStyles.time)} data-marimo-lens-row-time>
      {children}
      {time === undefined || now === undefined ? null : (
        <time dateTime={time}>{formatWhen(time, now)}</time>
      )}
    </span>
  );
}

function RowControls({ image, action }: { image?: ReactNode; action?: ReactNode }) {
  return (
    <>
      <span {...styleProps(listStyles.slot)} data-marimo-lens-row-image>
        {image ?? null}
      </span>
      <span {...styleProps(listStyles.slot)} data-marimo-lens-row-action>
        {action ?? null}
      </span>
    </>
  );
}

type RowShellProps = {
  chip: ReactNode;
  note: string;
  /** Where the request lives, for the row's tooltip and description. */
  where?: string;
  /** When the request was made, shown relative to `now` before the controls. */
  time?: string;
  now?: number;
  /** The tooltip's last line, such as where a committed request went. */
  status?: string;
  muted?: boolean;
  current?: boolean;
  highlighted?: boolean;
  /** The image button, when the request has an image. */
  image?: ReactNode;
  action?: ReactNode;
  /** Makes the row a button that takes the analyst to its item. */
  onActivate?: (event: MouseEvent<HTMLButtonElement>) => void;
  /** The target's ID, which the row's action names as its description. */
  targetId?: string;
  label?: string;
  disabled?: boolean;
  /** Whether the row shows its details, for a row that expands. It shows the whole note then. */
  expanded?: boolean;
  /** The ID of the details an expanding row shows. */
  controls?: string;
  caption?: ReactNode;
  [data: `data-${string}`]: string | undefined;
};

const PREVIEW_LENGTH = 180;

function preview(text: string) {
  if (text.length <= PREVIEW_LENGTH) {
    return text;
  }
  const characters = Array.from(text);
  if (characters.length <= PREVIEW_LENGTH) {
    return text;
  }
  const prefix = characters.slice(0, PREVIEW_LENGTH).join("");
  const whole = /\s/u.test(characters[PREVIEW_LENGTH]) ? prefix : prefix.replace(/\s+\S*$/u, "");
  return (whole.trimEnd() || prefix.trimEnd()) + "…";
}

export function RowShell({
  chip,
  note,
  where,
  time,
  now,
  status,
  muted = false,
  current = false,
  highlighted = false,
  image,
  action,
  onActivate,
  targetId,
  label,
  disabled,
  expanded,
  controls,
  caption,
  ...data
}: RowShellProps) {
  const { target, description, tooltip } = useRowTooltip(where, time, status);
  const [whole, setWhole] = useState(false);
  const shortNote = preview(note);
  const long = expanded === undefined && shortNote !== note;
  const body = (
    <>
      <span {...styleProps(listStyles.chip)}>{chip}</span>
      <span
        {...styleProps(listStyles.note, muted && listStyles.noteMuted)}
        data-marimo-lens-row-note
      >
        {(expanded ?? whole) ? note : shortNote}
      </span>
      <RowTime time={time} now={now}>
        {caption}
      </RowTime>
    </>
  );
  return (
    <div
      {...styleProps(listStyles.row, highlighted && listStyles.highlighted)}
      data-current={current ? "true" : undefined}
    >
      {onActivate ? (
        <button
          {...styleProps(ui.interactive, listStyles.target)}
          {...target}
          id={targetId}
          type="button"
          disabled={disabled}
          onClick={onActivate}
          onKeyDown={moveRowFocus}
          aria-current={current ? "true" : undefined}
          aria-expanded={expanded}
          aria-controls={expanded ? controls : undefined}
          aria-label={label}
          data-marimo-lens-row-target
          {...data}
        >
          {body}
        </button>
      ) : (
        <div {...styleProps(listStyles.target)} {...target} id={targetId} {...data}>
          {body}
        </div>
      )}
      <RowControls image={image} action={action} />
      {long ? (
        <button
          {...styleProps(ui.interactive, listStyles.moreText)}
          type="button"
          aria-expanded={whole}
          onClick={() => setWhole(!whole)}
        >
          {whole ? "Show less" : "Show more"}
        </button>
      ) : null}
      {description}
      {tooltip}
    </div>
  );
}

/**
 * A row control drawn as an icon, named for assistive technology by `label`
 * and shown to the pointer by `tooltip`, the same words unless it names them.
 * Its `tone` colors it: `act`, such as Mark read, in the link color because it is
 * what the row waits for, `quiet`, such as Reopen, muted, and `danger`, such
 * as Remove, muted until it turns destructive on hover or focus. A row's
 * control names the row's target in `describedBy`, so controls that share a
 * name, such as every Mark read, still say which request they act on.
 */
export function IconAction({
  icon,
  label,
  tooltip: hint = label,
  onClick,
  disabled,
  tone,
  describedBy,
  expanded,
  busy,
  ...data
}: {
  icon: ReactNode;
  label: string;
  tooltip?: string;
  onClick: () => void;
  disabled?: boolean;
  tone?: "act" | "quiet" | "danger";
  /** The ID of the element that says what the control acts on. */
  describedBy?: string;
  /** Whether the control's change is on its way. */
  busy?: boolean;
  /** Whether the surface the control opens is open. */
  expanded?: boolean;
  [data: `data-${string}`]: boolean | string | undefined;
}) {
  const { anchor, tooltip } = useTooltip(hint);
  return (
    <>
      <button
        {...styleProps(
          ...iconButtonStyles,
          tone === "act" && listStyles.actionAct,
          tone === "quiet" && listStyles.actionQuiet,
          tone === "danger" && ui.danger,
          listStyles.icon,
        )}
        {...anchor}
        type="button"
        disabled={disabled}
        onClick={onClick}
        aria-label={label}
        aria-describedby={describedBy}
        aria-expanded={expanded}
        aria-busy={busy || undefined}
        {...data}
      >
        {icon}
      </button>
      {tooltip}
    </>
  );
}
