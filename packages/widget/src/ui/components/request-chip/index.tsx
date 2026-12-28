import { create, props as styleProps } from "@stylexjs/stylex";
import { MessageSquare } from "lucide-react";

import { colors, fonts } from "../../../styles/tokens.stylex";

/** A stable label shared by the sheet and receipts. */
export function RequestChip({
  label,
  unread = false,
  current = false,
}: {
  label?: string;
  unread?: boolean;
  current?: boolean;
}) {
  return (
    <span
      {...styleProps(chipStyles.chip, unread && chipStyles.unread, current && chipStyles.current)}
      data-marimo-lens-chip={unread ? "unread" : "read"}
    >
      {label ?? <MessageSquare size={13} aria-hidden />}
    </span>
  );
}

const chipStyles = create({
  chip: {
    display: "inline-flex",
    minWidth: 24,
    minHeight: 20,
    alignItems: "center",
    color: colors.mutedForeground,
    fontFamily: fonts.mono,
    fontSize: 12,
    fontVariantNumeric: "tabular-nums",
  },
  current: {
    fontWeight: 600,
    color: colors.accentForeground,
  },
  unread: {
    color: colors.mutedForeground,
    fontWeight: 600,
  },
});
