import type {
  Author,
  CellNames,
  LensRequest,
  Selection,
  SelectionTarget,
} from "@marimo-lens/protocol";

import { NO_AGENTS, RequestsSchema, WIDGET_TRANSPORT_VERSION } from "@marimo-lens/protocol";
import { parse } from "valibot";

import { documentIdentity } from "@/notebook/document-identity";

import type { LensFields, PageLens } from "./page-lens";

import states from "../../protocol/tests/requests.json";

/** A named Lens state to render, and the steps that move it forward. */
export type Scenario = {
  title: string;
  fields: () => LensFields;
  steps: Array<{ label: string; apply: (lens: PageLens) => void }>;
};

const ANALYST: Author = { kind: "person", name: "Péter", color: "blue" };
const CLAUDE: Author = { kind: "agent", name: "Claude", color: "crimson" };
const CODEX: Author = { kind: "agent", name: "Codex", color: "cyan" };
const CELL_NAMES: CellNames = { Hbol: "load_sales", PKri: "net_chart", Xref: "trend_chart" };

function ago(minutes: number): string {
  return new Date(Date.now() - minutes * 60_000).toISOString();
}

function sha(id: string): string {
  let hash = 0;
  for (const character of id) {
    hash = (hash * 31 + character.charCodeAt(0)) >>> 0;
  }
  return hash.toString(16).padStart(8, "0").repeat(8);
}

function notebookTarget(cell: string): SelectionTarget {
  return {
    kind: "notebook",
    cellIds: [cell],
    documentId: documentIdentity(document),
    documentPath: "/",
  };
}

function selection({
  id,
  label,
  note,
  cell,
  minutes,
  author = ANALYST,
  at = [0.3, 0.6],
  target,
}: {
  id: string;
  label: string;
  note: string;
  cell: string;
  minutes: number;
  author?: Author;
  at?: [number, number];
  target?: SelectionTarget;
}): Selection {
  const createdAt = ago(minutes);
  const made: Selection = {
    id,
    label,
    note,
    description: { label: CELL_NAMES[cell] ?? `Cell ${cell}` },
    target:
      target ??
      (author.kind === "agent" ? { kind: "notebook", cellIds: [cell] } : notebookTarget(cell)),
    createdAt,
    anchor: { kind: "point", x: at[0], y: at[1] },
    snapshot: {
      status: "available",
      id: `image:${id}`,
      mediaType: "image/png",
      width: 480,
      height: 280,
      sha256: sha(id),
      capturedAt: createdAt,
    },
    author,
    comments: [],
  };
  // Python names each opening of a person's request.
  if (author.kind === "person") {
    made.opening = `e-${id}-1`;
  }
  return made;
}

/** A request on `cell` an agent replied to `minutes` ago, which the person read a minute later. */
function read({
  id,
  label,
  note,
  cell,
  minutes,
  summary,
}: {
  id: string;
  label: string;
  note: string;
  cell: string;
  minutes: number;
  summary: string;
}): Extract<LensRequest, { state: "read" }> {
  const made = selection({ id, label, note, cell, minutes: minutes + 3 });
  return {
    id,
    opening: `e-${id}-1`,
    channel: "selection",
    label,
    note,
    openedAt: made.createdAt,
    state: "read",
    resolvedAt: ago(minutes),
    summary,
    readAt: ago(Math.max(0, minutes - 1)),
    selection: { target: made.target, anchor: made.anchor, description: made.description },
    image: {
      sha256: sha(id),
      width: 480,
      height: 280,
      capturedAt: made.createdAt,
      outdated: false,
    },
  };
}

/** The same request before the person read the reply, with its receipt at `cell`. */
function replied(fields: Parameters<typeof read>[0]): Extract<LensRequest, { state: "replied" }> {
  const { readAt: _readAt, ...request } = read(fields);
  return { ...request, state: "replied", receipt: { cellId: fields.cell } };
}

function empty(): LensFields {
  return {
    state: { revision: 0, nextLabel: "S1", currentSelectionId: null, selections: [] },
    requests: [],
    record: { keeps: "notebook", path: "__marimo__/lens/sales.py.jsonl" },
    cellNames: CELL_NAMES,
    agents: {
      messaging: true,
      agents: [{ id: "p1-claude", name: "Claude Code" }],
      recipient: "p1-claude",
      chosen: null,
      pair: null,
      deliveries: {},
    },
  };
}

/** Every state a request without a mark has, from the protocol's fixture, moved to end a minute ago. */
function everyState(): Array<LensRequest> {
  const requests = parse(RequestsSchema, Object.values(states));
  const newest = Math.max(...requests.map(({ openedAt }) => Date.parse(openedAt)));
  const moved = (value: string) =>
    new Date(Date.parse(value) + Date.now() - 60_000 - newest).toISOString();
  const shifted: unknown = JSON.parse(
    JSON.stringify(requests).replaceAll(/"(\d{4}-\d{2}-\d{2}T[^"]+)"/g, (_text, value: string) =>
      JSON.stringify(moved(value)),
    ),
  );
  return parse(RequestsSchema, shifted);
}

function requestStates(): LensFields {
  return {
    ...empty(),
    state: { revision: 0, nextLabel: "S16", currentSelectionId: null, selections: [] },
    requests: everyState(),
  };
}

function gallery(): LensFields {
  return {
    ...requestStates(),
    state: {
      revision: 4,
      nextLabel: "S24",
      currentSelectionId: "s20",
      selections: [
        selection({
          id: "s20",
          label: "S20",
          note: "Why is Central so low compared with the other regions?",
          cell: "PKri",
          minutes: 1,
        }),
        selection({
          id: "s21",
          label: "S21",
          note: "Should this subtract chargebacks too?",
          cell: "Xref",
          minutes: 2,
          target: {
            kind: "code",
            cellIds: ["Xref"],
            lines: { start: 3, end: 4, text: '.mark_line(point=True)\n.encode(x="month:N")' },
            documentId: documentIdentity(document),
            documentPath: "/",
          },
        }),
        selection({
          id: "m22",
          label: "S22",
          note: "Central nets only 145 here, after 45 a month in refunds",
          cell: "PKri",
          minutes: 3,
          author: CLAUDE,
          at: [0.1, 0.8],
        }),
        selection({
          id: "m23",
          label: "S23",
          note: "West refunds run 20 to 22 a month",
          cell: "Xref",
          minutes: 3,
          author: CODEX,
          at: [0.7, 0.7],
        }),
      ],
    },
  };
}

function interplaySteps(): Scenario["steps"] {
  const asked = selection({
    id: "s1",
    label: "S1",
    note: "Why does Central sit so far below the others?",
    cell: "PKri",
    minutes: 0,
    at: [0.12, 0.85],
  });
  const pointed = selection({
    id: "m2",
    label: "S2",
    note: "Central loses 45 a month to refunds, the most of any region",
    cell: "PKri",
    minutes: 0,
    author: CLAUDE,
    at: [0.12, 0.7],
  });
  return [
    {
      label: "Péter asks about Central",
      apply: (lens) =>
        lens.set({
          state: {
            revision: 1,
            nextLabel: "S2",
            currentSelectionId: "s1",
            selections: [{ ...asked, createdAt: ago(0) }],
          },
        }),
    },
    {
      label: "Claude points back and comments",
      apply: (lens) => {
        const state = lens.fields.state;
        lens.set({
          state: {
            ...state,
            revision: state.revision + 1,
            nextLabel: "S3",
            selections: [
              ...state.selections.map((item) =>
                item.id === "s1"
                  ? {
                      ...item,
                      comments: [
                        {
                          id: "c1",
                          author: CLAUDE,
                          text: "Refunds explain it. See S2.",
                          createdAt: ago(0),
                        },
                      ],
                    }
                  : item,
              ),
              { ...pointed, createdAt: ago(0) },
            ],
          },
        });
      },
    },
    {
      label: "Claude edits the chart and resolves S1",
      apply: (lens) => {
        const state = lens.fields.state;
        const request = replied({
          id: "s1",
          label: "S1",
          note: asked.note,
          cell: "PKri",
          minutes: 0,
          summary: "The chart now nets out refunds, and the title says so.",
        });
        lens.set({
          state: {
            ...state,
            revision: state.revision + 1,
            currentSelectionId: null,
            selections: state.selections.filter((item) => item.id !== "s1"),
          },
          requests: [request],
        });
      },
    },
    {
      label: "Péter marks the reply read",
      apply: (lens) => {
        const [request] = lens.fields.requests;
        if (request) {
          void lens.readRequest(request.opening);
        }
      },
    },
    {
      label: "Claude undoes the edit for a chat request",
      apply: (lens) => {
        const [asked] = lens.fields.requests;
        if (!asked || asked.state === "open") {
          return;
        }
        const undoing = replied({
          id: "chat-1",
          label: "S9",
          note: "Show gross sales again",
          cell: "PKri",
          minutes: 0,
          summary: "The chart shows gross sales.",
        });
        const { label: _label, selection: _selection, image: _image, ...chat } = undoing;
        lens.set({
          requests: [
            {
              ...asked,
              code: { lost: "all", lostBy: { kind: "request", request: chat.id, at: ago(0) } },
              question: { about: "undone" },
            },
            {
              ...chat,
              channel: "chat",
              undid: [{ request: asked.id, label: asked.label, author: "Péter" }],
            },
          ],
        });
      },
    },
  ];
}

function volume(): LensFields {
  const notes = [
    "Why is Central so low compared with the other four regions this year?",
    "Sort",
    "Are these totals before or after refunds, and do they include the chargebacks?",
    "Label both charts with the same region colors so the comparison is easy",
  ];
  const cells = ["PKri", "Xref", "Hbol"];
  const selections = Array.from({ length: 36 }, (_, index) =>
    selection({
      id: `s${index + 1}`,
      label: `S${index + 1}`,
      note: notes[index % notes.length],
      cell: cells[index % cells.length],
      minutes: 60 - index,
      at: [0.05 + (index % 9) * 0.1, 0.2 + Math.floor(index / 9) * 0.18],
    }),
  );
  const marks = Array.from({ length: 4 }, (_, index) =>
    selection({
      id: `m${index}`,
      label: `S${37 + index}`,
      note: `Agent note ${index + 1} on this region`,
      cell: cells[index % cells.length],
      minutes: 5,
      author: index % 2 ? CODEX : CLAUDE,
      at: [0.15 + index * 0.2, 0.9],
    }),
  );
  return {
    ...empty(),
    state: {
      revision: 40,
      nextLabel: "S41",
      currentSelectionId: "s36",
      selections: [...selections, ...marks],
    },
    requests: Array.from({ length: 30 }, (_, index) =>
      read({
        id: `e${index}`,
        label: `S${100 + index}`,
        note: notes[index % notes.length],
        cell: cells[index % cells.length],
        minutes: 600 - index * 10,
        summary: "Done.",
      }),
    ),
  };
}

/**
 * The gallery with two agents connected and no pick: S20 went to Claude Code,
 * S21 could not be sent, and the sheet asks which agent receives requests.
 */
function agents(): LensFields {
  const sent = new Date(Date.now() - 2 * 60_000).toISOString();
  const failed = new Date(Date.now() - 60_000).toISOString();
  return {
    ...gallery(),
    agents: {
      messaging: true,
      agents: [
        { id: "p1-claude", name: "Claude Code" },
        { id: "p1-codex", name: "Codex" },
      ],
      recipient: null,
      chosen: null,
      pair: null,
      deliveries: {
        s20: { state: "sent", agent: "Claude Code", at: sent },
        s21: {
          state: "failed",
          agent: "Claude Code",
          at: failed,
          error: "Emit failed: HTTP 503 Service Unavailable",
        },
      },
    },
  };
}

/** Show an agent at work on the open selection `id`, as reading its brief does. */
function work(lens: PageLens, id: string, working: boolean): void {
  const { revision, selections } = lens.fields.state;
  const selection = selections.find((item) => item.id === id);
  if (!selection?.opening) {
    return;
  }
  const { label, target, opening: activityId } = selection;
  const header = { protocol: "marimo-lens.event", version: WIDGET_TRANSPORT_VERSION } as const;
  if (!working) {
    lens.attend({ ...header, type: "attention.activity.stop", payload: { activityId } });
    return;
  }
  lens.attend({
    ...header,
    type: "attention.activity.start",
    payload: {
      activityId,
      address: { kind: "selection", selectionId: id, revision, label, target },
      durationMs: 300_000,
    },
  });
}

/** One open request, whose note the analyst edits while another view changes it. */
function noteConflict(): LensFields {
  const asked = selection({
    id: "s1",
    label: "S1",
    note: "Check the March totals",
    cell: "PKri",
    minutes: 2,
    at: [0.12, 0.85],
  });
  return {
    ...empty(),
    state: { revision: 1, nextLabel: "S2", currentSelectionId: "s1", selections: [asked] },
  };
}

/** Change S1 as another view does, in one trait that carries `revisions` revisions. */
function changeElsewhere(
  lens: PageLens,
  revisions: number,
  update: (selection: Selection) => Selection,
): void {
  const state = lens.fields.state;
  lens.set({
    state: {
      ...state,
      revision: state.revision + revisions,
      selections: state.selections.map((item) => (item.id === "s1" ? update(item) : item)),
    },
  });
}

function noteConflictSteps(): Scenario["steps"] {
  const long = [
    "Compare March with last year before changing the totals.",
    "Central and West both report refunds late, so their March totals move once the April close lands. Keep the refunds column, split Central by store, and check whether the dip survives the restated numbers before we explain it.",
    "If it does, flag Central for the regional review and note the stores that drive it. If it does not, say so in the chart caption and leave the totals.",
  ].join("\n\n");
  return [
    {
      label: "Another view saves a long note",
      apply: (lens) => changeElsewhere(lens, 1, (item) => ({ ...item, note: long })),
    },
    {
      label: "Another view resolves and reopens S1 within a second",
      // The reopened request keeps its note and time, and has a new opening.
      apply: (lens) =>
        changeElsewhere(lens, 2, (item) => ({
          ...item,
          opening: lens.opening(item.id),
          previousResolution: { opening: item.opening ?? "e-s1-1", summary: "Checked the totals." },
        })),
    },
  ];
}

/** The gallery with one agent connected, which receives every committed request. */
function oneAgent(): LensFields {
  const sent = new Date(Date.now() - 60_000).toISOString();
  return {
    ...gallery(),
    agents: {
      messaging: true,
      agents: [{ id: "p1-claude", name: "Claude Code" }],
      recipient: "p1-claude",
      chosen: null,
      pair: null,
      deliveries: {
        s20: { state: "sent", agent: "Claude Code", at: sent },
        s21: { state: "sent", agent: "Claude Code", at: sent },
      },
    },
  };
}

/** The gallery with messaging and no agent connected, with marimo's pair prompt to copy. */
function noAgent(): LensFields {
  return {
    ...gallery(),
    agents: {
      ...NO_AGENTS,
      messaging: true,
      pair: [
        "Pair with me on this running marimo notebook.",
        "",
        "URL: http://127.0.0.1:2718",
        "Notebook: nb-sales (use --notebook for execution)",
        "",
        "Run `uvx marimo@latest pair --help` first.",
        "Use `uvx marimo@latest` for all marimo commands.",
      ].join("\n"),
    },
  };
}

/** The gallery where Lens cannot message agents, as in `marimo run` or Pyodide. */
function messagingOff(): LensFields {
  return { ...gallery(), agents: NO_AGENTS };
}

/**
 * Resolve the oldest open selection, placing its receipt as Python does: below
 * the DOM target a DOM request was made on, even when notebook cells feed that
 * target, and below the cell of any other request.
 */
function resolveResult(lens: PageLens): void {
  const { state, requests } = lens.fields;
  const [selection, ...others] = state.selections;
  if (!selection) {
    throw new Error("Select a result before resolving it");
  }
  const { target, anchor, description } = selection;
  lens.set({
    state: {
      ...state,
      revision: state.revision + 1,
      currentSelectionId: null,
      selections: others,
    },
    requests: [
      ...requests,
      {
        id: selection.id,
        opening: selection.opening ?? lens.opening(selection.id),
        channel: "selection",
        label: selection.label,
        note: selection.note,
        openedAt: selection.createdAt,
        state: "replied",
        resolvedAt: new Date().toISOString(),
        summary: "Checked the result",
        receipt: target.kind === "dom" ? { target } : { cellId: target.cellIds[0] },
        selection: { target, anchor, description },
      },
    ],
  });
}

/** A reply on a report row, to a request made in an earlier load of `view`. */
function reportReply(
  fields: Omit<Parameters<typeof read>[0], "cell">,
  view: string,
  row: string,
): LensRequest {
  const { selection: _selection, image: _image, ...request } = replied({ ...fields, cell: "Rg1n" });
  return {
    ...request,
    receipt: {
      target: {
        kind: "dom",
        cellIds: [],
        sources: [],
        documentId: "document:earlier-load",
        documentPath: "/report.html",
        viewKey: view,
        sourceKey: "reports/sales.py",
        domSelector: `#${row}`,
      },
    },
  };
}

/**
 * The sales report page after a reload. One receipt answers a request made on
 * a region row in an earlier load of this view, and one answers a request
 * made in the churn review, which this view does not show. The person read the
 * reply to an earlier request on `Rg1n`, which computes the region totals. The
 * Lens picks figures and paragraphs everywhere, and the report view picks its
 * own targets.
 */
function report(): LensFields {
  return {
    ...empty(),
    agents: NO_AGENTS,
    selector: "figure, p",
    requests: [
      read({
        id: "r-totals",
        label: "S5",
        note: "Round the region totals to millions",
        cell: "Rg1n",
        minutes: 90,
        summary: "Rounded the totals",
      }),
      reportReply(
        {
          id: "r-south",
          label: "S7",
          note: "Split refunds out of the South total",
          summary: "Moved refunds",
          minutes: 30,
        },
        "sales-report",
        "region-south",
      ),
      reportReply(
        {
          id: "r-churn",
          label: "S9",
          note: "Compare the North row with churn",
          summary: "Added churn",
          minutes: 20,
        },
        "churn-review",
        "region-north",
      ),
    ],
  };
}

/**
 * A current request on the net chart with earlier requests on the chart and
 * on `load_sales`, which feeds it. The related requests list the chart's
 * alone. The steps make the next read slow, partial, or refused, so each
 * state of the disclosure shows.
 */
function related(): LensFields {
  return {
    ...empty(),
    state: {
      revision: 2,
      nextLabel: "S5",
      currentSelectionId: "s4",
      selections: [
        selection({
          id: "s4",
          label: "S4",
          note: "Why does Central net so little?",
          cell: "PKri",
          minutes: 1,
        }),
      ],
    },
    requests: [
      read({
        id: "s1",
        label: "S1",
        note: "Drop refunds from net",
        cell: "Hbol",
        minutes: 50,
        summary: "Net subtracts refunds.",
      }),
      read({
        id: "s2",
        label: "S2",
        note: "Show every month on the chart",
        cell: "PKri",
        minutes: 30,
        summary: "The chart shows all twelve months.",
      }),
      read({
        id: "s3",
        label: "S3",
        note: "Label each region by its net sales",
        cell: "PKri",
        minutes: 10,
        summary: "Each bar shows its net sales.",
      }),
    ],
  };
}

export const SCENARIOS = {
  gallery: { title: "Every row: marks and requests", fields: gallery, steps: [] },
  states: { title: "Every state of a request", fields: requestStates, steps: [] },
  "no-agent": { title: "No agent connected: copy the agent prompt", fields: noAgent, steps: [] },
  "one-agent": { title: "One agent connected", fields: oneAgent, steps: [] },
  agents: { title: "Two agents: pick who receives requests", fields: agents, steps: [] },
  "messaging-off": { title: "No agent messaging", fields: messagingOff, steps: [] },
  "agent-interplay": { title: "Agent interplay", fields: empty, steps: interplaySteps() },
  "note-conflict": {
    title: "Another view changes the note you are writing",
    fields: noteConflict,
    steps: noteConflictSteps(),
  },
  working: {
    title: "An agent works on a request, and the record stays in this session",
    fields: () => ({ ...oneAgent(), record: { keeps: "session" } }),
    steps: [
      { label: "Claude reads the brief of S20", apply: (lens) => work(lens, "s20", true) },
      { label: "Claude stops", apply: (lens) => work(lens, "s20", false) },
    ],
  },
  related: {
    title: "Related requests on the current request",
    fields: related,
    steps: [
      {
        label: "Answer the next read slowly",
        apply: (lens) => lens.relatedAs({ kind: "slow", ms: 1500 }),
      },
      {
        label: "Answer from the newest part of the record",
        apply: (lens) => lens.relatedAs({ kind: "answer", history: "partial" }),
      },
      {
        label: "Refuse the next read",
        apply: (lens) =>
          lens.relatedAs({ kind: "fail", message: "The notebook runtime is unavailable." }),
      },
    ],
  },
  volume: { title: "Volume: 40 open, 30 earlier", fields: volume, steps: [] },
  empty: { title: "Empty", fields: empty, steps: [] },
  studio: {
    title: "Studio view",
    fields: () => ({ ...empty(), agents: NO_AGENTS }),
    steps: [{ label: "Resolve result", apply: resolveResult }],
  },
  report: {
    title: "Sales report view",
    fields: report,
    steps: [{ label: "Resolve result", apply: resolveResult }],
  },
} satisfies Record<string, Scenario>;

/** The scenario a page names, or the stress gallery. */
export function scenarioNamed(name: string): Scenario {
  const found = Object.entries(SCENARIOS).find(([key]) => key === name);
  return found ? found[1] : SCENARIOS.gallery;
}
