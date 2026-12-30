import type { CodeLines } from "./contracts/selection";

/** Where a code target's lines are now, 1-based and inclusive. */
export type LineRange = { start: number; end: number };

/**
 * Find the selected lines in a cell's current code. The recorded text, line
 * for line, wins first: of its occurrences, the one nearest the recorded start.
 * Otherwise the recorded range holds while the code still has those lines and
 * one of them, not blank, still reads as recorded, as after an edit inside the
 * range. Otherwise the lines are gone and the target is unavailable.
 *
 * Python follows code targets by the same rule in `_core/notebook/code_lines.py`.
 */
export function followLines(code: string, lines: CodeLines): LineRange | null {
  const current = code.split("\n");
  const selected = lines.text.split("\n");
  let found: number | null = null;
  for (let start = 1; start + selected.length - 1 <= current.length; start += 1) {
    if (!selected.every((line, offset) => current[start - 1 + offset] === line)) {
      continue;
    }
    if (found === null || Math.abs(start - lines.start) < Math.abs(found - lines.start)) {
      found = start;
    }
  }
  if (found !== null) {
    return { start: found, end: found + selected.length - 1 };
  }
  const held =
    lines.end <= current.length &&
    selected.some(
      (line, offset) => line.trim() !== "" && current[lines.start - 1 + offset] === line,
    );
  return held ? { start: lines.start, end: lines.end } : null;
}
