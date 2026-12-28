import type { Author, Comment } from "@marimo-lens/protocol";

import { props as styleProps } from "@stylexjs/stylex";

import { useNow } from "@/hooks/use-now";
import { markColor } from "@/selection/mark-color";
import { AgentIcon } from "@/ui/components/agent-icon";
import { formatExactTime, formatWhen } from "@/ui/relative-time";

import { markThreadStyles } from "./styles";

export function MarkAuthor({ author }: { author: Author }) {
  return (
    <span {...styleProps(markThreadStyles.author)} style={markColor(author)}>
      {author.kind === "agent" ? (
        <AgentIcon name={author.name} {...styleProps(markThreadStyles.agentIcon)} size={13} />
      ) : null}
      {author.name}
    </span>
  );
}

/** A mark's comments, oldest first, each by its author. */
export function MarkComments({ comments }: { comments: ReadonlyArray<Comment> }) {
  const now = useNow();
  if (comments.length === 0) {
    return null;
  }
  return (
    <ol {...styleProps(markThreadStyles.comments)} aria-label="Comments">
      {comments.map((comment) => (
        <li
          key={comment.id}
          {...styleProps(markThreadStyles.comment)}
          style={markColor(comment.author)}
        >
          <header {...styleProps(markThreadStyles.commentHeader)}>
            <MarkAuthor author={comment.author} />
            <time
              {...styleProps(markThreadStyles.time)}
              dateTime={comment.createdAt}
              title={formatExactTime(comment.createdAt)}
            >
              {formatWhen(comment.createdAt, now)}
            </time>
          </header>
          <p {...styleProps(markThreadStyles.text)}>{comment.text}</p>
        </li>
      ))}
    </ol>
  );
}
