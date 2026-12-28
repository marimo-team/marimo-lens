import type { Dispatch, FocusEvent, ReactNode, SetStateAction } from "react";

import { createContext, useContext, useEffect, useCallback, useMemo, useState } from "react";

type Source = { id: string };
const HighlightContext = createContext<{
  active: Source | null;
  set: Dispatch<SetStateAction<Source | null>>;
} | null>(null);

/** Preview a selection across the notebook and sheet without changing the kernel's current request. */
export function SelectionHighlight({ children }: { children: ReactNode }) {
  const [active, set] = useState<Source | null>(null);
  const value = useMemo(() => ({ active, set }), [active]);
  return <HighlightContext value={value}>{children}</HighlightContext>;
}

export function useSelectionHighlight(id: string) {
  const context = useContext(HighlightContext);
  const set = context?.set;
  // A disappearing row must leave a newer preview of the same mark intact.
  const source = useMemo(() => ({ id }), [id]);
  const clear = useCallback(() => {
    set?.((active) => (active === source ? null : active));
  }, [set, source]);
  useEffect(() => clear, [clear]);
  return {
    highlighted: context?.active?.id === id,
    handlers: {
      onPointerEnter: () => set?.(source),
      onPointerLeave: clear,
      onFocus: (event: FocusEvent) => {
        if (event.target.matches(":focus-visible")) {
          set?.(source);
        }
      },
      onBlur: clear,
    },
  };
}
