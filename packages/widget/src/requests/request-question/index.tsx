import { create, props as styleProps } from "@stylexjs/stylex";
import { useId } from "react";

import type { Asking } from "@/requests/words";

import { useLens } from "@/context/lens-context";
import { ANSWERS, questionText } from "@/requests/words";
import { buttonStyles } from "@/styles/primitives";
import { focusHolder } from "@/ui/focus";

import { colors, media } from "../../styles/tokens.stylex";

/**
 * Why Lens asks whether a request is still wanted, and the person's three
 * answers. It shows on the request's row, on its receipt, and on the reply
 * of the request that undid it.
 */
export function RequestQuestion({ request }: { request: Asking }) {
  const { state, actions } = useLens();
  const textId = useId();
  return (
    <fieldset
      {...styleProps(styles.question)}
      aria-labelledby={textId}
      data-marimo-lens-question={request.id}
    >
      <p {...styleProps(styles.text)} id={textId}>
        {questionText(request, state.requests)}
      </p>
      <div {...styleProps(styles.answers)}>
        {ANSWERS.map(({ standing, text }) => (
          <button
            key={text}
            {...styleProps(...buttonStyles, styles.answer)}
            type="button"
            onClick={(event) => {
              // The question leaves with its buttons, so focus moves to what held it.
              focusHolder(event.currentTarget);
              actions.answer(request, standing);
            }}
            data-marimo-lens-answer={standing ?? "later"}
          >
            {text}
          </button>
        ))}
      </div>
    </fieldset>
  );
}

const styles = create({
  question: {
    display: "grid",
    gap: 6,
    minWidth: 0,
    margin: 0,
    padding: 0,
    borderWidth: 0,
  },
  text: {
    margin: 0,
    fontSize: 13,
    lineHeight: "18px",
    overflowWrap: "anywhere",
  },
  answers: {
    display: "flex",
    flexWrap: "wrap",
    gap: 6,
  },
  answer: {
    minHeight: { default: 28, [media.coarsePointer]: 44 },
    color: { default: colors.foreground, [media.forcedColors]: "ButtonText" },
    borderWidth: 1,
    borderStyle: "solid",
    borderColor: { default: colors.controlBorder, [media.forcedColors]: "ButtonText" },
    fontSize: 12,
    fontWeight: 500,
  },
});
