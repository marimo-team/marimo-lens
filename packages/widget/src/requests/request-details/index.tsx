import type { AnsweredRequest } from "@marimo-lens/protocol";

import { create, props as styleProps } from "@stylexjs/stylex";

import { useLens } from "@/context/lens-context";
import { useNow } from "@/hooks/use-now";
import { RequestQuestion } from "@/requests/request-question";
import { factLines, undidText, undoneAsking } from "@/requests/words";

import { colors } from "../../styles/tokens.stylex";

/**
 * What an agent replied and what became of it, for the request's row and its
 * receipt: the summary, what the code and the person say now, and the earlier
 * requests the reply undid, each with the question it raised.
 */
export function RequestDetails({ request }: { request: AnsweredRequest }) {
  const { requests } = useLens().state;
  const now = useNow();
  const undid = undidText(request, requests);
  return (
    <>
      <p
        {...styleProps(styles.text, request.summary === undefined && styles.muted)}
        data-marimo-lens-request-summary
      >
        {request.summary ?? "The agent left no summary."}
      </p>
      {[...factLines(request, requests, now), ...(undid === undefined ? [] : [undid])].map(
        (line) => (
          <p key={line} {...styleProps(styles.text, styles.muted)} data-marimo-lens-request-fact>
            {line}
          </p>
        ),
      )}
      {undoneAsking(request, requests).map((undone) => (
        <RequestQuestion key={undone.opening} request={undone} />
      ))}
    </>
  );
}

const styles = create({
  text: {
    margin: 0,
    fontSize: 13,
    lineHeight: "18px",
    overflowWrap: "anywhere",
    whiteSpace: "pre-line",
  },
  muted: {
    color: colors.mutedForeground,
  },
});
