import { props as styleProps } from "@stylexjs/stylex";
import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";

import { ui } from "@/styles/primitives";

import { pairStyles } from "./styles";

/**
 * Copies marimo's pair prompt, which the analyst pastes into their agent so it
 * connects to this notebook. Where the browser refuses the clipboard, as on a
 * plain HTTP address, the prompt shows selected for a manual copy.
 */
export function PairPrompt({ prompt }: { prompt: string }) {
  const [copy, setCopy] = useState<"idle" | "copied" | "manual">("idle");
  useEffect(() => {
    if (copy !== "copied") {
      return;
    }
    const timer = window.setTimeout(() => setCopy("idle"), 2000);
    return () => window.clearTimeout(timer);
  }, [copy]);
  const onClick = () => {
    const clipboard = navigator.clipboard as Clipboard | undefined;
    if (clipboard === undefined) {
      setCopy("manual");
      return;
    }
    clipboard.writeText(prompt).then(
      () => setCopy("copied"),
      () => setCopy("manual"),
    );
  };
  return (
    <>
      <button
        {...styleProps(ui.interactive, ui.pressable, pairStyles.action)}
        type="button"
        onClick={onClick}
        data-marimo-lens-pair-copy
      >
        {copy === "copied" ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
        {copy === "copied" ? "Copied" : "Copy agent prompt"}
      </button>
      {copy === "manual" ? (
        <textarea
          {...styleProps(pairStyles.prompt)}
          aria-label="Agent prompt"
          readOnly
          value={prompt}
          ref={(area) => area?.select()}
          data-marimo-lens-pair-prompt
        />
      ) : null}
    </>
  );
}
