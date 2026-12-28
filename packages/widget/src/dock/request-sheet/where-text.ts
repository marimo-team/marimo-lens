import type { CellNames, SelectionTarget } from "@marimo-lens/protocol";

import { UNNAMED_CELL } from "@/notebook/target-info";

/**
 * Where a target lives, in the analyst's words: the cell's name, or "Unnamed
 * cell", and for code its lines, such as "net_chart · lines 3 to 4". Returns
 * undefined for a cell the notebook no longer has.
 */
export function whereText(
  target: SelectionTarget | undefined,
  names: CellNames,
): string | undefined {
  const cellId = target?.cellIds[0];
  if (!target || cellId === undefined || !Object.hasOwn(names, cellId)) {
    return undefined;
  }
  const name = names[cellId] ?? UNNAMED_CELL;
  if (target.kind !== "code") {
    return name;
  }
  const { lines } = target;
  if (!lines) {
    return `${name} · code`;
  }
  return lines.start === lines.end
    ? `${name} · line ${lines.start}`
    : `${name} · lines ${lines.start} to ${lines.end}`;
}
