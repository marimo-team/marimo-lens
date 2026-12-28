import { create, props as styleProps } from "@stylexjs/stylex";
import { useId, useRef, useState } from "react";

import { useLens } from "@/context/lens-context";
import { buttonStyles } from "@/styles/primitives";

import { colors, fonts, media } from "../../styles/tokens.stylex";

/**
 * Where the record is, at the foot of the sheet. A record in the notebook's
 * folder can stop for the rest of the kernel. That cannot be taken back, so
 * the first press says what it means.
 */
export function RecordFooter() {
  const { state, actions } = useLens();
  const { record } = state;
  const footer = useRef<HTMLElement>(null);
  const [asked, setAsked] = useState(false);
  const meaningId = useId();
  return (
    <footer
      ref={footer}
      {...styleProps(styles.footer)}
      tabIndex={-1}
      data-marimo-lens-record={record.keeps}
    >
      {record.keeps === "session" ? (
        <p {...styleProps(styles.text)}>
          These requests stay in this session and end with the kernel.
        </p>
      ) : (
        <>
          <div {...styleProps(styles.line)}>
            <p {...styleProps(styles.text)}>
              {record.path === null ? (
                "Save this notebook so Lens can write its record."
              ) : (
                <>
                  Recorded in <code {...styleProps(styles.code)}>{record.path}</code>
                </>
              )}
            </p>
            <button
              {...styleProps(...buttonStyles, styles.button)}
              type="button"
              aria-expanded={asked}
              aria-controls={meaningId}
              onClick={() => setAsked(!asked)}
            >
              {asked ? "Keep writing" : "Stop writing"}
            </button>
          </div>
          <div {...styleProps(styles.meaning)} id={meaningId} hidden={!asked}>
            <p {...styleProps(styles.text)}>
              Until the kernel restarts, Lens writes nothing more to disk and keeps requests in this
              session. To make that permanent, set{" "}
              <code {...styleProps(styles.code)}>{'record = "session"'}</code> under{" "}
              <code {...styleProps(styles.code)}>[tool.marimo-lens]</code>.
            </p>
            <button
              {...styleProps(...buttonStyles, styles.button, styles.outline)}
              type="button"
              onClick={() => {
                // The button leaves once the kernel stops, so the footer takes its focus.
                footer.current?.focus();
                actions.stopRecord();
              }}
              data-marimo-lens-record-stop
            >
              Stop writing
            </button>
          </div>
        </>
      )}
    </footer>
  );
}

const styles = create({
  footer: {
    display: "grid",
    gap: 6,
    padding: "6px 8px 6px 16px",
    borderTopWidth: 1,
    borderTopStyle: "solid",
    borderTopColor: colors.border,
    color: colors.mutedForeground,
    outline: { ":focus-visible": `2px solid ${colors.focus}` },
    outlineOffset: -2,
  },
  line: {
    display: "flex",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  text: {
    margin: 0,
    minWidth: 0,
    fontSize: 12,
    lineHeight: "16px",
    overflowWrap: "anywhere",
  },
  code: {
    fontFamily: fonts.mono,
    fontSize: 11,
  },
  meaning: {
    display: { default: "grid", ":is([hidden])": "none" },
    gap: 6,
    justifyItems: "start",
    paddingBottom: 4,
  },
  button: {
    flexShrink: 0,
    minHeight: { default: 28, [media.coarsePointer]: 44 },
    color: { default: colors.mutedForeground, [media.forcedColors]: "ButtonText" },
    fontSize: 12,
  },
  outline: {
    color: { default: colors.foreground, [media.forcedColors]: "ButtonText" },
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: { default: colors.controlBorder, [media.forcedColors]: "ButtonText" },
  },
});
