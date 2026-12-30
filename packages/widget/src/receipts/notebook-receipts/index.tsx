import type {
  AnsweredRequest,
  DomSelectionTarget,
  LensRequest,
  ReceiptPlace,
} from "@marimo-lens/protocol";
import type { ReactNode } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import type { Leaving } from "@/hooks/use-leaving";
import type { ReceiptPlacement } from "@/notebook/notebook-surface";

import { useLens } from "@/context/lens-context";
import { useLeaving } from "@/hooks/use-leaving";
import { useNotebookDom } from "@/notebook/notebook-dom-context";
import { rootStyles } from "@/styles/root";
import { focusDock } from "@/ui/focus";
import { useLensTheme } from "@/ui/theme";

import { darkTheme, lightTheme, markTheme } from "../../styles/tokens.stylex";
import { ReceiptCard } from "../receipt-card";
import { refreshPlacedReceipts, registerReceipt } from "../receipt-registry";
import { receiptStyles } from "../styles";
import { placeTargetReceipt } from "../target-placement";

// Matches the fold transition, after which a receipt marked read leaves.
const LEAVE_MS = 180;

/** Where a group of receipts shows: below a cell, or below the DOM target a request pointed at. */
type Place =
  | { kind: "cell"; cellId: string; underCode: boolean }
  | { kind: "target"; target: DomSelectionTarget };

type KeyedPlace = { key: string; place: Place };

type Hosts = {
  cells: Map<HTMLElement, ReceiptPlacement>;
  targets: Map<HTMLElement, DomSelectionTarget>;
};

/** A reply the person has not read, with the place its receipt shows at. */
type Receipt = AnsweredRequest & { receipt: ReceiptPlace };

function hasReceipt(request: LensRequest): request is Receipt {
  return request.state === "replied" && request.receipt !== undefined;
}

const openingOf = ({ opening }: LensRequest) => opening;

/**
 * Show each receipt below the output of its cell, or below the DOM target its
 * request pointed at, in the page's own flow. The receipts move, reflow, and
 * wrap with their cells and targets and cover nothing. A receipt whose cell or
 * target is not on the page, or whose target this document's view does not
 * show, shows in the requests sheet alone, which reads where each receipt
 * landed after every pass.
 */
export function NotebookReceipts({ css }: { css: string }) {
  const { requests } = useLens().state;
  const dom = useNotebookDom();
  const receipts = useMemo(() => requests.filter(hasReceipt), [requests]);
  const [hosts] = useState<Hosts>(() => ({ cells: new Map(), targets: new Map() }));
  // A place shows its receipts oldest first, a leaving one in its place.
  const shown = useLeaving(receipts, openingOf, LEAVE_MS).toSorted((first, second) =>
    first.item.resolvedAt.localeCompare(second.item.resolvedAt),
  );
  const groups = new Map<string, { place: Place; receipts: Array<Leaving<Receipt>> }>();
  for (const entry of shown) {
    const found = placeOf(entry.item.receipt);
    const group = groups.get(found.key);
    if (group) {
      group.receipts.push(entry);
    } else {
      groups.set(found.key, { place: found.place, receipts: [entry] });
    }
  }
  const places = JSON.stringify([...groups.keys()]);
  useLayoutEffect(() => {
    if (places === "[]") {
      return;
    }
    // Each pass finds every target again, so a remounted target takes its
    // receipts with it and one this view no longer shows drops them.
    const place = () => {
      dom.placeReceipts(hosts.cells.values());
      for (const [host, target] of hosts.targets) {
        placeTargetReceipt(dom, host, target);
      }
      refreshPlacedReceipts(dom.document);
    };
    place();
    return dom.subscribeReceiptPlacement(place);
  }, [dom, hosts, places]);

  return [...groups].map(([key, { place, receipts }]) => (
    <PlaceHost key={key} placeKey={key} place={place} css={css} hosts={hosts}>
      {receipts.map((entry) => (
        <Entry key={entry.key} leaving={entry.leaving}>
          <InlineReceipt request={entry.item} />
        </Entry>
      ))}
    </PlaceHost>
  ));
}

function placeOf(receipt: ReceiptPlace): KeyedPlace {
  if ("cellId" in receipt) {
    const { cellId, at } = receipt;
    return {
      key: `${cellId}:${at ?? "output"}`,
      place: { kind: "cell", cellId, underCode: at === "code" },
    };
  }
  // The view, or the page where the host names no view, the source, and the
  // selector name one place, which the same request reopened and resolved
  // again in a reloaded document shares.
  const { target } = receipt;
  const { documentPath, viewKey, sourceKey, domSelector } = target;
  const page = viewKey === undefined ? documentPath : null;
  return {
    key: `dom:${JSON.stringify([viewKey ?? null, page, sourceKey ?? null, domSelector])}`,
    place: { kind: "target", target },
  };
}

function InlineReceipt({ request }: { request: Receipt }) {
  const dom = useNotebookDom();
  const release = useRef<(() => void) | null>(null);
  return (
    <ReceiptCard
      request={request}
      register={(shown) => {
        release.current?.();
        release.current = shown ? registerReceipt(dom.document, request.opening, shown) : null;
      }}
    />
  );
}

function Entry({ leaving, children }: { leaving: boolean; children: ReactNode }) {
  const dom = useNotebookDom();
  const entry = useRef<HTMLDivElement>(null);
  // A receipt that leaves with focus inside it hands the focus to the dock.
  useLayoutEffect(() => {
    if (leaving && entry.current?.contains(dom.activeElement)) {
      focusDock(dom);
    }
  }, [dom, leaving]);
  return (
    <div
      ref={entry}
      {...styleProps(receiptStyles.entry, leaving && receiptStyles.leaving)}
      data-marimo-lens-receipt-leaving={leaving || undefined}
    >
      <div {...styleProps(receiptStyles.fold)}>{children}</div>
    </div>
  );
}

function PlaceHost({
  placeKey,
  place,
  css,
  hosts,
  children,
}: {
  placeKey: string;
  place: Place;
  css: string;
  hosts: Hosts;
  children: ReactNode;
}) {
  const dom = useNotebookDom();
  const theme = useLensTheme();
  const [root, setRoot] = useState<ShadowRoot | null>(null);
  // The key names the place, so the host follows the key and not each render's place object.
  const track = useEffectEvent((host: HTMLElement) => {
    if (place.kind === "cell") {
      hosts.cells.set(host, { host, cellId: place.cellId, underCode: place.underCode });
    } else {
      hosts.targets.set(host, place.target);
    }
  });
  const cellId = place.kind === "cell" ? place.cellId : null;
  useLayoutEffect(() => {
    const host = dom.createReceiptHost(cellId);
    const shadow = host.attachShadow({ mode: "open" });
    track(host);
    // oxlint-disable-next-line react/set-state-in-effect -- The portal renders once its root exists.
    setRoot(shadow);
    return () => {
      hosts.cells.delete(host);
      hosts.targets.delete(host);
      host.remove();
    };
  }, [dom, hosts, cellId, placeKey]);
  if (!root) {
    return null;
  }
  return createPortal(
    <>
      <style>{css}</style>
      <div
        className={`marimo_lens ${
          styleProps(
            rootStyles.base,
            receiptStyles.root,
            theme === "dark" ? darkTheme : lightTheme,
            markTheme,
          ).className
        }`}
        data-marimo-lens-root
        data-marimo-lens-ui
      >
        <div {...styleProps(receiptStyles.cell)}>{children}</div>
      </div>
    </>,
    root,
  );
}
