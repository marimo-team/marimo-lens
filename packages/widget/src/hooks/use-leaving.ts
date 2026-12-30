import { useEffect, useState } from "react";

export type Leaving<T> = { item: T; key: string; leaving: boolean };

type Gone<T> = { item: T; key: string; after: string | null };

/**
 * Keep each item that left `items` in its place for `ms`, flagged as
 * leaving, so its exit can collapse instead of jumping. Items that stay keep
 * their order, and a leaving item keeps the slot it had. `items` must keep
 * its identity while its contents do.
 */
export function useLeaving<T>(
  items: ReadonlyArray<T>,
  keyOf: (item: T) => string,
  ms: number,
): Array<Leaving<T>> {
  const [shown, setShown] = useState<{
    items: ReadonlyArray<T>;
    gone: ReadonlyArray<Gone<T>>;
  }>({ items, gone: [] });
  let { gone } = shown;
  const staying = new Set(items.map(keyOf));
  if (shown.items !== items) {
    // Leaving in the render that dropped the item keeps its element, so the
    // exit has a start to animate from and focus inside it is still there.
    const left = shown.items.flatMap((item, index) =>
      staying.has(keyOf(item))
        ? []
        : [
            {
              item,
              key: keyOf(item),
              after: index === 0 ? null : keyOf(shown.items[index - 1]),
            },
          ],
    );
    gone = [...gone.filter(({ key }) => !staying.has(key)), ...left];
    setShown({ items, gone });
  }
  useEffect(() => {
    if (gone.length === 0) {
      return undefined;
    }
    const timer = setTimeout(() => {
      setShown((current) => ({
        ...current,
        gone: current.gone.filter((entry) => !gone.includes(entry)),
      }));
    }, ms);
    return () => clearTimeout(timer);
  }, [gone, ms]);
  const rows: Array<Leaving<T>> = items.map((item) => ({ item, key: keyOf(item), leaving: false }));
  for (const { item, key, after } of gone) {
    const index = after === null ? -1 : rows.findIndex((row) => row.key === after);
    rows.splice(index + 1, 0, { item, key, leaving: true });
  }
  return rows;
}
