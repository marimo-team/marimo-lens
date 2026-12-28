import type { RefObject } from "react";

import { props as styleProps } from "@stylexjs/stylex";
import { AlertCircle, Image as ImageIcon, LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { LensProtocolError, errorMessage } from "@/anywidget/error";
import { useLens } from "@/context/lens-context";
import { useObjectUrl } from "@/hooks/use-object-url";
import { usePresence } from "@/hooks/use-presence";
import { iconButtonStyles, ui } from "@/styles/primitives";
import { useAnchoredSurface } from "@/ui/anchored-surface";
import { IconAction } from "@/ui/components/request-row";

import { PANEL_WIDTH, panelStyles } from "./styles";

/** An annotated image a row can show: the PNG's digest and size. */
export type RowImage = {
  sha256: string;
  width: number;
  height: number;
  /** The image was taken before the selection moved. */
  outdated: boolean;
};

/**
 * The image button of a row and the panel it opens: the one way to see the
 * annotated image a request carries, the image vision-capable agents read.
 * The panel names the request and the image's size, repeats the note, and
 * closes with its button, Escape, or a second press on the image button. It
 * grows from the image button as it opens and fades as it closes.
 */
export function ImageButton({
  label,
  note,
  image,
}: {
  label: string;
  note: string;
  image: RowImage;
}) {
  const [open, setOpen] = useState(false);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const { ref: panelRef, mounted: panelMounted } = usePresence<HTMLDialogElement>(open);
  const wrapper = useRef<HTMLSpanElement>(null);
  const close = () => {
    setOpen(false);
    wrapper.current?.querySelector<HTMLButtonElement>("button")?.focus();
  };
  return (
    <span ref={wrapper} {...styleProps(panelStyles.wrapper)}>
      <IconAction
        icon={<ImageIcon size={16} aria-hidden="true" />}
        label={`View image of ${label}`}
        tooltip="View image"
        expanded={open}
        onClick={() => {
          setTrigger(wrapper.current);
          setOpen((shown) => !shown);
        }}
        data-marimo-lens-view-image
      />
      {panelMounted && trigger ? (
        <ImagePanel
          surface={panelRef}
          open={open}
          anchor={trigger}
          label={label}
          note={note}
          image={image}
          onClose={close}
        />
      ) : null}
    </span>
  );
}

function ImagePanel({
  surface,
  open,
  anchor,
  label,
  note,
  image,
  onClose,
}: {
  surface: RefObject<HTMLDialogElement | null>;
  open: boolean;
  anchor: HTMLElement;
  label: string;
  note: string;
  image: RowImage;
  onClose: () => void;
}) {
  const { actions } = useLens();
  const rect = anchor.getBoundingClientRect();
  const position = useAnchoredSurface({
    anchor: { element: anchor, rect },
    open: true,
    preferredPlacement: rect.top < 320 ? "below" : "above",
    gap: 8,
    width: PANEL_WIDTH,
    surfaceRef: surface,
  });
  const loaded = useObjectUrl(image.sha256, () => actions.loadImage(image.sha256));
  // The panel takes focus when it opens, so Escape reaches it.
  useEffect(() => {
    surface.current?.querySelector<HTMLButtonElement>("[data-marimo-lens-image-close]")?.focus();
  }, [surface]);
  // The sheet contains its layout, so the panel renders in the Lens root,
  // where fixed positioning places it against the viewport.
  const host = anchor.closest("[data-marimo-lens-root]") ?? anchor.ownerDocument.body;
  return createPortal(
    <dialog
      ref={surface}
      open
      inert={!open}
      {...styleProps(panelStyles.panel)}
      style={position.style}
      data-placement={position.placement}
      data-marimo-lens-image-panel
      data-marimo-lens-ui
      aria-label={`Selection image for ${label}`}
      onKeyDown={(event) => {
        if (event.key !== "Escape") {
          return;
        }
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}
    >
      <header {...styleProps(panelStyles.header)}>
        <div {...styleProps(panelStyles.heading)}>
          <strong {...styleProps(panelStyles.title)}>Selection image</strong>
          <span {...styleProps(panelStyles.metadata)}>
            {label} · {image.width} × {image.height}
          </span>
        </div>
        <button
          {...styleProps(...iconButtonStyles)}
          type="button"
          onClick={onClose}
          aria-label="Close image"
          data-marimo-lens-image-close
        >
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <p {...styleProps(panelStyles.note, !note && panelStyles.noteEmpty)}>
        {note || "No note added"}
      </p>
      <div {...styleProps(panelStyles.image)} aria-busy={loaded === null ? "true" : undefined}>
        {loaded && "url" in loaded ? (
          <img
            {...styleProps(panelStyles.bitmap)}
            src={loaded.url}
            width={image.width}
            height={image.height}
            alt={`${label} as the analyst saw it`}
            data-marimo-lens-image
          />
        ) : loaded === null ? (
          <span {...styleProps(panelStyles.status)}>
            <LoaderCircle {...styleProps(ui.spin)} size={16} aria-hidden="true" /> Loading image…
          </span>
        ) : (
          <span
            {...styleProps(panelStyles.status, panelStyles.error)}
            data-marimo-lens-image={
              loaded.error instanceof LensProtocolError && loaded.error.code === "image_not_found"
                ? "missing"
                : "unavailable"
            }
          >
            <AlertCircle size={16} aria-hidden="true" />{" "}
            {loaded.error instanceof LensProtocolError && loaded.error.code === "image_not_found"
              ? `Lens no longer holds the image ${label} showed.`
              : errorMessage(loaded.error, "The image could not load.")}
          </span>
        )}
      </div>
      <footer {...styleProps(panelStyles.caption)}>
        <span>This annotated image is available to vision-capable agents.</span>
        {image.outdated ? (
          <strong {...styleProps(panelStyles.warning)}>
            Captured before this selection moved.
          </strong>
        ) : null}
      </footer>
    </dialog>,
    host,
  );
}
