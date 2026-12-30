import type { LensRequest } from "@marimo-lens/protocol";

import { props as styleProps } from "@stylexjs/stylex";
import { useLayoutEffect, useMemo, useState } from "react";

import { useLens } from "@/context/lens-context";
import { useLeaving } from "@/hooks/use-leaving";
import { useNow } from "@/hooks/use-now";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { ui } from "@/styles/primitives";
import { listStyles } from "@/ui/components/request-row/styles";
import { focusBesideLeaving, moveRowFocus } from "@/ui/focus";

import type { SheetRow } from "./sheet-rows";

import { RequestRow } from "./request-row";
import { SelectionRow } from "./selection-row";
import { sheetRows } from "./sheet-rows";

// Matches the collapse transition, after which a row that left is gone.
const LEAVE_MS = 140;

const rowId = ({ id }: { id: string }) => id;

/** Both lists keep a row in place while it collapses, and hand its focus to the row beside it. */
function useRows<Row extends { id: string }>(rows: ReadonlyArray<Row>) {
  const dom = useNotebookDom();
  const shown = useLeaving(rows, rowId, LEAVE_MS);
  useLayoutEffect(() => focusBesideLeaving(dom), [dom, rows]);
  return shown;
}

/** The Now tab: one row for each request, which it keeps while the request changes state. */
export function NowList() {
  const { state } = useLens();
  const { now } = useMemo(() => sheetRows(state), [state]);
  const rows = useRows(now);
  const clock = useNow();
  if (rows.length === 0) {
    return (
      <p {...styleProps(listStyles.empty)} data-marimo-lens-now-empty>
        Nothing is open.
      </p>
    );
  }
  return (
    <ul {...styleProps(listStyles.list)} aria-label="Now">
      {rows.map(({ item, key, leaving }) => (
        <li
          key={key}
          {...styleProps(listStyles.item, leaving && listStyles.leaving)}
          {...rowData(item)}
          aria-hidden={leaving || undefined}
        >
          <div {...styleProps(listStyles.fold)}>
            {item.kind === "selection" ? (
              <SelectionRow selection={item.selection} now={clock} />
            ) : (
              <RequestRow request={item.request} time={item.time} now={clock} />
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

function rowData(row: SheetRow) {
  return row.kind === "selection"
    ? {
        "data-marimo-lens-request-row": row.selection.author.kind === "agent" ? "mark" : "open",
        "data-marimo-lens-request-id": row.id,
        "data-marimo-lens-selection-cluster": row.id,
      }
    : requestData(row.request);
}

function requestData({ id, state }: LensRequest) {
  return { "data-marimo-lens-request-row": state, "data-marimo-lens-request-id": id };
}

const FIRST_PAGE = 10;
const PAGE = 25;

/** The Earlier tab: ten rows, then 25 more each time the person asks. */
export function EarlierList() {
  const { state } = useLens();
  const { earlier } = useMemo(() => sheetRows(state), [state]);
  const [shown, setShown] = useState(FIRST_PAGE);
  const page = useMemo(() => earlier.slice(0, shown), [earlier, shown]);
  const rows = useRows(page);
  const clock = useNow();
  const hidden = earlier.length - shown;
  return (
    <ul {...styleProps(listStyles.list)} aria-label="Earlier">
      {rows.map(({ item, key, leaving }) => (
        <li
          key={key}
          {...styleProps(listStyles.item, leaving && listStyles.leaving)}
          {...requestData(item)}
          aria-hidden={leaving || undefined}
        >
          <div {...styleProps(listStyles.fold)}>
            <RequestRow request={item} time={item.readAt} now={clock} />
          </div>
        </li>
      ))}
      {hidden > 0 ? (
        <li>
          <button
            {...styleProps(ui.interactive, listStyles.more)}
            type="button"
            onClick={() => setShown((count) => count + PAGE)}
            onKeyDown={moveRowFocus}
            data-marimo-lens-row-target
          >
            Show {Math.min(PAGE, hidden)} more
          </button>
        </li>
      ) : null}
    </ul>
  );
}
