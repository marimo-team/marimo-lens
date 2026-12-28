import { afterEach } from "vite-plus/test";

import { unmountAll } from "./render";

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

afterEach(unmountAll);

if (!HTMLElement.prototype.scrollTo) {
  Object.defineProperty(HTMLElement.prototype, "scrollTo", {
    configurable: true,
    value(this: HTMLElement, options: ScrollToOptions) {
      this.scrollTop = options.top ?? this.scrollTop;
      this.scrollLeft = options.left ?? this.scrollLeft;
    },
  });
}

if (!globalThis.matchMedia) {
  Object.assign(globalThis, {
    matchMedia: () => ({
      matches: false,
      media: "",
      onchange: null,
      addEventListener() {},
      removeEventListener() {},
      addListener() {},
      removeListener() {},
      dispatchEvent: () => false,
    }),
  });
}

if (!("ResizeObserver" in globalThis)) {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.assign(globalThis, { ResizeObserver: ResizeObserverStub });
}

// jsdom gives each iframe a fresh window without the stubs above.
const frameDocument = Object.getOwnPropertyDescriptors(HTMLIFrameElement.prototype).contentDocument
  .get;
if (!frameDocument) {
  throw new Error("jsdom requires an iframe contentDocument getter");
}
Object.defineProperty(HTMLIFrameElement.prototype, "contentDocument", {
  configurable: true,
  get(this: HTMLIFrameElement) {
    const frame = frameDocument.call(this);
    const view = frame?.defaultView;
    if (view && !view.ResizeObserver) {
      view.ResizeObserver = globalThis.ResizeObserver;
    }
    if (view && !view.matchMedia) {
      view.matchMedia = globalThis.matchMedia;
    }
    return frame;
  },
});

// jsdom lays nothing out, so this reads what the browser's answer depends on.
function laidOut(element: Element | null): boolean {
  if (element === null) {
    return true;
  }
  const parent = element.parentElement;
  const folded =
    parent?.localName === "details" &&
    !parent.hasAttribute("open") &&
    element.localName !== "summary";
  return !folded && getComputedStyle(element).display !== "none" && laidOut(parent);
}

if (!Element.prototype.checkVisibility) {
  Object.defineProperty(Element.prototype, "checkVisibility", {
    configurable: true,
    writable: true,
    value(this: Element, options: CheckVisibilityOptions = {}) {
      return (
        laidOut(this) &&
        (!options.visibilityProperty || getComputedStyle(this).visibility !== "hidden")
      );
    },
  });
}

if (!HTMLDialogElement.prototype.showModal) {
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.setAttribute("open", "");
      },
    },
    close: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.removeAttribute("open");
      },
    },
  });
}

if (!globalThis.CSS) {
  Object.assign(globalThis, { CSS: {} });
}
if (!CSS.escape) {
  Object.assign(CSS, { escape: (value: string) => value.replaceAll('"', String.raw`\"`) });
}
