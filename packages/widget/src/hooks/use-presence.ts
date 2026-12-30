import { useLayoutEffect, useRef, useState } from "react";

/**
 * Keep an element mounted through its exit transition.
 *
 * The element carries `data-open` while it is open, so its styles describe a
 * closed look and an open look and transition between them. Opening mounts
 * it in the same commit as the change that opened it. Closing removes
 * `data-open` and unmounts the element once the transitions it then runs
 * have finished, or at once when it runs none, as under reduced motion. A
 * reopen during the exit reverses the transition from where it is.
 */
export function usePresence<E extends HTMLElement>(open: boolean) {
  const ref = useRef<E | null>(null);
  const [mounted, setMounted] = useState(open);
  if (open && !mounted) {
    setMounted(true);
  }
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) {
      return;
    }
    if (open) {
      // A layout read applies the closed look first, so the open look
      // transitions from it on the element's first frame.
      element.getBoundingClientRect();
      element.dataset.open = "true";
      return;
    }
    delete element.dataset.open;
    // jsdom implements no Web Animations, and an element there exits at once.
    const running = "getAnimations" in element ? element.getAnimations() : [];
    if (running.length === 0) {
      setMounted(false);
      return;
    }
    let current = true;
    void Promise.allSettled(running.map((animation) => animation.finished)).then(() => {
      if (current) {
        setMounted(false);
      }
    });
    return () => {
      current = false;
    };
  }, [open, mounted]);
  return { ref, mounted };
}
