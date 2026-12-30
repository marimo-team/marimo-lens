import type { AnsweredRequest, LensRequest, Question, Standing } from "@marimo-lens/protocol";

import { boundedUtf16 } from "@marimo-lens/protocol";

import { formatMoment } from "@/ui/relative-time";

/** What the person answers when Lens asks whether a request is still wanted. */
export const ANSWERS = [
  { standing: "confirmed", text: "Still wanted" },
  { standing: "withdrawn", text: "No longer wanted" },
  { standing: null, text: "Not now" },
] as const satisfies ReadonlyArray<{ standing: Standing | null; text: string }>;

const WANTED = { confirmed: "still wanted", withdrawn: "no longer wanted" } as const;

const MAX_NAME = 60;

/** Name a request by its label, or a chat request by its first words. */
export function requestName({ label, note }: { label?: string; note?: string }): string {
  if (label !== undefined || !note) {
    return label ?? "a chat request";
  }
  const words = boundedUtf16(note, MAX_NAME);
  return `“${words === note ? note : `${words.trimEnd()}…`}”`;
}

/** The request asking whether it is still wanted. */
export type Asking = AnsweredRequest & { question: Question };

export function asks(request: LensRequest | undefined): request is Asking {
  return request !== undefined && request.state !== "open" && request.question !== undefined;
}

/** One sentence that says why Lens asks, and the question. */
export function questionText(request: Asking, requests: ReadonlyArray<LensRequest>): string {
  const { question } = request;
  const name = requestName(request);
  switch (question.about) {
    case "undone":
      return `${lossText(request, requests)} Is ${name} still wanted?`;
    case "answer":
      return `${question.by} took “${question.quote}” as ${WANTED[question.standing]}. Is that right for ${name}?`;
    case "disagreement":
      return `${saidText(question.said, name)} Is it still wanted?`;
  }
}

/** What took the request's change out of the code, such as "S1's change was undone by S4." */
function lossText(request: AnsweredRequest, requests: ReadonlyArray<LensRequest>): string {
  const change = request.label
    ? `${request.label}'s change`
    : `The change for ${requestName(request)}`;
  const how = request.code?.lost === "partly" ? "partly undone" : "undone";
  return `${change} was ${how}${lostByText(request, requests)}.`;
}

function lostByText(request: AnsweredRequest, requests: ReadonlyArray<LensRequest>): string {
  const by = request.code?.lostBy;
  switch (by?.kind) {
    case "request":
      return ` by ${requestName({ label: by.label, note: requests.find(({ id }) => id === by.request)?.note })}`;
    case "file":
      return " by a change to the notebook file";
    case "edit":
      return " by an edit in the notebook";
    case undefined:
      return "";
  }
}

type Said = Extract<Question, { about: "disagreement" }>["said"];

/** Who said what, such as "Ana still wants S1, Ben does not." */
function saidText(said: Said, name: string): string {
  const of = (standing: Standing | null) => said.filter((head) => head.standing === standing);
  const parts = [
    ...of("confirmed").map(({ by }, index) =>
      index === 0 ? `${by} still wants ${name}` : `${by} does too`,
    ),
    ...of("withdrawn").map(({ by }, index) =>
      index === 0 && of("confirmed").length === 0
        ? `${by} no longer wants ${name}`
        : `${by} does not`,
    ),
    ...of(null).map(({ by }) => `${by} left it open`),
  ];
  return `${parts.join(", ")}.`;
}

/** What the code and the person say about a request, one line each. */
export function factLines(
  request: AnsweredRequest,
  requests: ReadonlyArray<LensRequest>,
  now: number,
): Array<string> {
  const { code, standing, question } = request;
  const lines: Array<string> = [];
  // The question already says what was undone.
  if (code?.lost && question?.about !== "undone") {
    lines.push(lossText(request, requests));
  }
  if (code?.unknown) {
    const { count, reason } = code.unknown;
    lines.push(
      `Lens cannot tell whether ${count === 1 ? "1 change still holds" : `${count} changes still hold`}: ${reason}`,
    );
  }
  if (code?.unreached) {
    const { count, reason } = code.unreached;
    lines.push(
      `${count === 1 ? "1 kept change" : `${count} kept changes`} may not reach the output: ${reason}`,
    );
  }
  if (standing) {
    const { value, by, at } = standing;
    lines.push(`${by} said ${formatMoment(at, now)} that this is ${WANTED[value]}.`);
  }
  return lines;
}

/** The earlier requests a reply undid, such as "This undid S1 from Ana and S4." */
export function undidText(
  request: AnsweredRequest,
  requests: ReadonlyArray<LensRequest>,
): string | undefined {
  if (!request.undid) {
    return undefined;
  }
  const names = request.undid.map(({ request: id, label, author }) => {
    const name = requestName({ label, note: requests.find((entry) => entry.id === id)?.note });
    return author === undefined ? name : `${name} from ${author}`;
  });
  return `This undid ${LIST.format(names)}.`;
}

const LIST = new Intl.ListFormat("en", { type: "conjunction" });

/**
 * A request's state in a word or two, for its row and its receipt: that its
 * kernel stopped, that an agent replied, or what the reply undid while that
 * asks whether it is still wanted.
 */
export function stateText(
  request: LensRequest,
  requests: ReadonlyArray<LensRequest>,
): string | undefined {
  if (request.state === "open") {
    return request.interrupted ? "Interrupted" : undefined;
  }
  const undone = undoneAsking(request, requests);
  if (undone.length > 0) {
    return `Undid ${LIST.format(undone.map(({ label }) => label ?? "a chat request"))}`;
  }
  return request.state === "replied" ? "Replied" : undefined;
}

/** The requests this reply undid that ask whether they are still wanted. */
export function undoneAsking(
  request: AnsweredRequest,
  requests: ReadonlyArray<LensRequest>,
): Array<Asking> {
  const undone = new Set(request.undid?.map((entry) => entry.request));
  return requests.filter(asks).filter(({ id }) => undone.has(id));
}
