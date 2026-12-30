import { act } from "react";
import { afterEach, describe, expect, test } from "vite-plus/test";

import { deferred } from "@/testing/fixtures";
import { render } from "@/testing/render";

import { usePresence } from "./use-presence";

function Panel({ open }: { open: boolean }) {
  const { ref, mounted } = usePresence<HTMLDivElement>(open);
  return mounted ? <div ref={ref} data-panel /> : null;
}

const panel = () => document.querySelector<HTMLElement>("[data-panel]");

/**
 * Give elements one exit transition each time they close, finished when the
 * test says so. jsdom implements no Web Animations of its own.
 */
function runTransitions() {
  const exits: Array<ReturnType<typeof deferred<void>>> = [];
  Object.defineProperty(HTMLElement.prototype, "getAnimations", {
    configurable: true,
    value: () => {
      const exit = deferred<void>();
      exits.push(exit);
      return [{ finished: exit.promise }];
    },
  });
  return exits;
}

afterEach(() => {
  Reflect.deleteProperty(HTMLElement.prototype, "getAnimations");
});

describe("usePresence", () => {
  test("mounts an opened element in the same commit and marks it open", () => {
    const view = render(<Panel open={false} />);
    expect(panel()).toBeNull();

    view.rerender(<Panel open />);

    expect(panel()?.dataset.open).toBe("true");
  });

  test("unmounts at once when the element runs no exit transition", () => {
    const view = render(<Panel open />);

    view.rerender(<Panel open={false} />);

    expect(panel()).toBeNull();
  });

  test("keeps the element through its exit transition, without data-open", async () => {
    const exits = runTransitions();
    const view = render(<Panel open />);

    view.rerender(<Panel open={false} />);
    expect(panel()).not.toBeNull();
    expect(panel()?.dataset.open).toBeUndefined();

    await act(async () => exits[0].resolve());
    expect(panel()).toBeNull();
  });

  test("stays mounted and open when it reopens during the exit", async () => {
    const exits = runTransitions();
    const view = render(<Panel open />);

    view.rerender(<Panel open={false} />);
    view.rerender(<Panel open />);
    await act(async () => exits[0].resolve());

    expect(panel()?.dataset.open).toBe("true");
  });
});
