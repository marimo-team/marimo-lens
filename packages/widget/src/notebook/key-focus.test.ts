import { afterEach, describe, expect, test, vi } from "vite-plus/test";

import { takesKeyAsText } from "@/notebook/key-focus";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

const FIELDS = {
  "a text input": "<input />",
  "a search input": '<input type="search" />',
  "a text area": "<textarea></textarea>",
  "a code editor": '<div contenteditable="true"><span tabindex="0"></span></div>',
  "an element that hides its content": "<closed-field></closed-field>",
};
const OTHERS = {
  "the page": "<p></p>",
  "a button": "<button></button>",
  "a checkbox": '<input type="checkbox" />',
  "read-only content": '<div contenteditable="false"></div>',
};

describe("a key with Option or Alt", () => {
  test.each(Object.entries(FIELDS))("types a letter in %s on macOS", (_, html) => {
    platform("MacIntel");
    expect(press(html, "ł")).toBe(true);
    expect(press(html, "¬")).toBe(true);
    expect(press(html, "Dead")).toBe(true);
  });

  test.each(Object.entries(FIELDS))(
    "types nothing in %s elsewhere, unless its layout does",
    (_, html) => {
      platform("Linux x86_64");
      expect(press(html, "l")).toBe(false);
      expect(press(html, "L")).toBe(false);
      expect(press(html, "ł")).toBe(true);
    },
  );

  test.each(Object.entries(OTHERS))("types nothing on %s", (_, html) => {
    platform("MacIntel");
    expect(press(html, "ł")).toBe(false);
  });
});

function platform(name: string) {
  vi.spyOn(window.navigator, "platform", "get").mockReturnValue(name);
}

/** Press Option/Alt with the L key where focus would be in `html`. */
function press(html: string, key: string): boolean {
  document.body.innerHTML = html;
  const target = document.body.querySelector("[tabindex]") ?? document.body.firstElementChild!;
  let typed = false;
  document.addEventListener("keydown", (event) => (typed = takesKeyAsText(event)), { once: true });
  target.dispatchEvent(
    new KeyboardEvent("keydown", {
      key,
      code: "KeyL",
      altKey: true,
      bubbles: true,
      composed: true,
    }),
  );
  return typed;
}
