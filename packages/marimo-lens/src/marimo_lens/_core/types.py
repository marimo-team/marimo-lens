"""The JSON-safe shapes Lens returns: targets, recorded requests, and diagnostics."""

from __future__ import annotations

from typing import Literal, NotRequired, TypeAlias

# pydantic validates typing_extensions TypedDicts on every supported Python.
from typing_extensions import TypedDict


class RecordReference(TypedDict):
    """Whether the notebook's record file holds every resolved request.

    `saved` means it does. `unsaved` means the notebook has no file name,
    so Lens keeps resolved requests in memory and writes them once it has one.
    `session` means the notebook runtime keeps them in memory until it
    restarts, as in a marimo app or marimo's Pyodide runtime. `failed` means
    Lens could not write, move, or read the record. Lens writes waiting lines
    again at the next resolution and at every record read, such as
    `history()`, `check()`, or a requests sheet refresh. `reason` explains the
    last three.
    """

    status: Literal["saved", "unsaved", "session", "failed"]
    reason: NotRequired[str]


class NotebookTarget(TypedDict):
    """A notebook cell's output.

    `text` narrows the target to the one element of the output that shows
    that text, as an agent's mark on a table row or label does. A target
    without a document, as an agent's mark has, shows in every document that
    renders the cell, or every such document of the `viewKey` and
    `sourceKey` it names, which `DomTarget` describes.
    """

    kind: Literal["notebook"]
    cellIds: list[str]
    text: NotRequired[str]
    documentId: NotRequired[str]
    documentPath: NotRequired[str]
    viewKey: NotRequired[str]
    sourceKey: NotRequired[str]
    hostPage: NotRequired[Literal[True]]


class TargetSource(TypedDict):
    """A resolved notebook cell and optional symbolic value selector."""

    cellId: str
    selector: str | None


class DomTarget(TypedDict):
    """An element under the Lens's `dom_selector`, with the cells that produced it.

    `documentId` names the browser document the analyst selected in and
    ends when that page reloads. `documentPath` is that page's URL path.
    `viewKey` and `sourceKey` are the stable names a host gives the
    logical view and the notebook source it renders, each absent when the host
    names none. The target shows and reopens only in a document with the same
    view and source, and `domSelector` finds the element only in that view.
    `hostPage` is True for a target made in a page outside marimo and
    absent for one made in marimo's own.
    """

    kind: Literal["dom"]
    cellIds: list[str]
    sources: list[TargetSource]
    documentId: str
    documentPath: str
    viewKey: NotRequired[str]
    sourceKey: NotRequired[str]
    hostPage: NotRequired[Literal[True]]
    domSelector: str


class CodeLines(TypedDict):
    """Whole lines of a cell's code, 1-based and inclusive, with the text they held."""

    start: int
    end: int
    text: str


class CodeTarget(TypedDict):
    """A cell's code, or the line range `lines` of it.

    `lines` is absent when the analyst selected the whole cell. The text
    finds the lines again after edits move them, and `Mark.lines` says
    where they are now.
    """

    kind: Literal["code"]
    cellIds: list[str]
    lines: NotRequired[CodeLines]
    documentId: str
    documentPath: str
    viewKey: NotRequired[str]
    sourceKey: NotRequired[str]
    hostPage: NotRequired[Literal[True]]


Target: TypeAlias = NotebookTarget | DomTarget | CodeTarget


class RenderSource(TypedDict):
    """Client-supplied rendering location, separate from notebook provenance."""

    path: str
    line: NotRequired[int]
    column: NotRequired[int]
    symbol: NotRequired[str]


class TargetMedia(TypedDict):
    """The file a target shows part of, with its page or time span in seconds."""

    path: str
    page: NotRequired[int]
    start: NotRequired[float]
    end: NotRequired[float]


class TargetDescription(TypedDict):
    """Bounded presentation captured when the selection was created."""

    label: str
    detail: NotRequired[str]
    renderSource: NotRequired[RenderSource]
    media: NotRequired[TargetMedia]


class RecordedStatement(TypedDict):
    """One statement a recorded request added to a cell or removed from it.

    `change` is what the request did, fixed when it resolved. `now` is
    what the cell's code shows on this read. An `added` statement is
    `present` while it stands in the cell as written, `edited` when other
    code stands in its place that may still hold the change, `moved` when it
    is gone from the cell and `movedTo` names other cells, and `missing` when it is gone. A `removed` statement is
    `absent` while it stays out of the cell and `restored` when it is
    back. `editedTo` is the code that stands in place of an `edited`
    statement, and None for every other. `movedTo` lists the other cells that
    now hold a `moved` statement, or that define a name it defined and the cell no longer
    defines. When no cell does, it lists the cells the request or edit that
    removed or rewrote it changed to hold what the statement inserted or to make a call the
    cell stopped making, as when a refactor moves code into a helper. It is
    empty for every other statement.
    """

    code: str
    change: Literal["added", "removed"]
    now: Literal["present", "edited", "moved", "missing", "absent", "restored"]
    movedTo: list[str]
    editedTo: str | None


class RecordedChange(TypedDict):
    """One cell a recorded request changed, and what the cell's code shows now.

    `cellId` is the current cell that continues the changed cell, or None
    when it no longer exists or Lens cannot locate it. `status` is a fact
    about the code, not about whether anyone still wants the change:

    - `present` when every statement the request added stands in that cell
      as written and those it removed are still gone.
    - `removed` when the code went back to what it was, the cell was
      deleted, or what the change added is gone and its names are no longer
      bound.
    - `rewritten` when other code took the place of what the change added:
      its code moved to other cells, or the code in its place holds nothing
      the change inserted or turns it around.
    - `unknown` when a statement or sentence was edited in place and the
      code does not show the change gone, when the cell does not parse, when
      the record did not keep the code, or when the snapshot cannot show the
      cell.

    `changedBy` names the request or edit that removed, rewrote, or edited
    the change, `"unrecorded"` for an edit the record does not hold, such as one
    made where Lens could not follow the notebook, or None when the record
    left out code from that period or holds code that does not parse. It is
    None for a present change and for an unknown one no edit explains.

    `effect` says whether a present change can take effect, and is None
    for every other status. It is `unknown` when the change may modify in
    place an object the cell reads from another cell, such as `df["x"] = 1`,
    `items.append(x)`, or a call whose result the cell drops, since marimo
    reruns no cell for a mutation. It is
    `shadowed` when every statement the change added assigns names that a
    later statement of the cell assigns again before anything reads them.
    Otherwise, for a request that pointed at cells, it is `reaches` when the
    change's cell is one of them, feeds them, or reads them, and `detached`
    when it does none of that. It is None for a request that pointed at no
    cells, and for an edit. `reason` says in a sentence why the status is
    unknown or why the effect is not `reaches`, and is None otherwise.

    `reach` says whether the cell feeds what is being asked about, in the
    current dataflow: `cell` when it is one of the cells asked about,
    `upstream` when it is upstream of them, `unrelated` otherwise, and
    None when the read named no cells.

    `statements` holds the statements the request added, then those it
    removed, at most 8 of each. It is empty when the record did not keep the
    code or the snapshot cannot show the cell.
    """

    cellId: str | None
    name: str | None
    status: Literal["present", "removed", "rewritten", "unknown"]
    changedBy: str | None
    effect: Literal["reaches", "detached", "shadowed", "unknown"] | None
    reason: str | None
    reach: Literal["cell", "upstream", "unrelated"] | None
    statements: list[RecordedStatement]


class RecordedActor(TypedDict):
    """A person, an agent, or the notebook file.

    `source` says where `id` comes from: `host` for the identity the
    notebook host gave a client, `git` for a digest of the git author
    email, `os` for the operating-system user, `agent` for the ID marimo
    addresses an agent by, `name` for an identity known only by the name
    someone gave, and `file` for the notebook file. Two actors are the same
    when their kind, source, and ID match. `name` is the label Lens shows.
    """

    kind: Literal["person", "agent", "file"]
    source: Literal["host", "git", "os", "agent", "name", "file"]
    id: str
    name: str


class RecordedStanding(TypedDict):
    """Whether the person still wants a recorded request, in their own word.

    Only a person sets it, in the requests sheet or by confirming an agent's
    proposal there, and code never derives it. `value` is `confirmed` or
    `withdrawn`, `author` the person who said it, `setAt` when, and
    `quote` their answer as the agent quoted it, or None.
    """

    value: Literal["confirmed", "withdrawn"]
    author: RecordedActor
    setAt: str
    quote: str | None


class RecordedImage(TypedDict):
    """The annotated PNG the analyst saw when a selection request resolved.

    `outdated` is true when the selection moved after the image was taken,
    so its marker shows an earlier point or region. `path` is the PNG file
    in the notebook's `__marimo__/lens/images/` folder, or None when the
    record keeps no readable file, as for a notebook without a file name or in
    marimo's Pyodide runtime.
    """

    sha256: str
    width: int
    height: int
    capturedAt: str
    outdated: bool
    path: str | None


class RecordedProposal(TypedDict):
    """A standing an agent proposed that the analyst has not answered yet.

    `value` is the proposed standing. The agent named by `by` proposed it
    at `proposedAt` based on the person's words in `quote`. The person sets
    the standing and keeps the quote if their answer matches.
    """

    id: str
    value: Literal["confirmed", "withdrawn"]
    by: RecordedActor
    quote: str
    proposedAt: str


class RecordedDelivery(TypedDict):
    """One send of a request to an agent connected to the notebook.

    `agent` is the agent's name and `agentId` the ID marimo addresses it
    by. `outcome` is `sent`, with the `messageId` marimo returned, or
    `failed`, with the `error` the send raised. `at` is when.
    """

    agent: str
    agentId: str
    outcome: Literal["sent", "failed"]
    messageId: str | None
    error: str | None
    at: str


class RecordedUndone(TypedDict):
    """An earlier recorded change a resolution undid, as the resolver reported it.

    `request` and `label` name the earlier request, `cellId` the cell
    whose change was undone, and `author` and `standing` that request's
    author and standing when it was undone. `reportedBy` passed the
    request in `undoes=`, which reports that `requester`, who asked for
    the resolving request, agreed to this reversal.
    """

    request: str
    label: str | None
    cellId: str
    author: RecordedActor | None
    standing: Literal["confirmed", "withdrawn"] | None
    requester: RecordedActor | None
    reportedBy: RecordedActor | None


class RecordedPart(TypedDict):
    """The part of its cells a selection request pointed at, and where its mark sat.

    `on` is `"output"` for a cell's output, `"dom"` for a DOM root the
    Lens was configured with, and `"code"` for the cell's code. `values`
    are the selectors of the values the target shows, one for each of its
    sources, with None for a cell's whole output. `output` is the authored `data-marimo-lens-output` identity of the logical
    output of its cells the mark sat on, and `id` the authored
    `data-marimo-lens-part` identity within that output, each None when no
    attribute named one. Every rendering of an output or part carries the
    same identities, so they are the facts that name a part across documents
    and targets. A part identity names a part only within its output: two
    outputs of one cell can each hold a part `"2012"`.

    The other fields belong to one rendering. `document` is the path of the
    browser document the selection was made in, or None for a target that
    names no document, as an agent's mark. `view` and `source` are the
    target's `viewKey` and `sourceKey`, or None when the host named none.
    `hostPage` is whether a page outside marimo made the selection.
    `selector` names a DOM target in that view. `element` is the path from the output or root to the
    chart, image, or text element the mark sat on, or None when it sat on the
    output itself, and `text` is the text that element showed. `at` is the
    point `[x, y]` or region `[x, y, width, height]` in fractions of that
    rendering of the output.
    """

    on: Literal["output", "dom", "code"]
    values: list[str | None]
    output: str | None
    id: str | None
    document: str | None
    view: str | None
    source: str | None
    hostPage: bool
    selector: str | None
    element: str | None
    text: str | None
    at: list[float]


class RecordedRequest(TypedDict):
    """One resolved request from the notebook's record.

    `note` is the analyst's note for a selection request and the analyst's
    message as the agent quoted it for a chat request. `author` made the
    request: the person who made a selection, or who asked in chat when the
    agent that opened it said, and None otherwise. `resolvedBy` resolved
    it, as the resolver named itself. The `state` starts at `"replied"` and
    becomes `"read"` when a person marks that reply read or answers a question
    on it. `readAt` gives the first read time, or None until then.
    `standing` is what a person said they still want, or None if unset or
    disputed. `proposal` is the latest unanswered proposal. `summary` is what the
    agent reported when it resolved the request. `cellIds` are the current
    cells the request pointed at: a selection's producing cells, or the cells
    the agent named for a chat request. `part` is the part of those cells a
    selection pointed at, or None for a chat request. `image` is the
    selection's annotated PNG, or None for a chat request or a selection
    without a captured image. `opening` is the event ID of the opening
    this row resolved, which a reopened request's next resolution does not
    share. `deliveries` are the sends of that opening to an agent, oldest
    first. `undoes` names each
    earlier change the request undid that the resolver reported the
    requester agreed to.
    """

    id: str
    opening: str
    channel: Literal["selection", "chat"]
    label: str | None
    author: RecordedActor | None
    resolvedBy: RecordedActor | None
    standing: RecordedStanding | None
    proposal: RecordedProposal | None
    note: str
    summary: str | None
    openedAt: str
    resolvedAt: str
    state: Literal["replied", "read"]
    readAt: str | None
    cellIds: list[str]
    part: RecordedPart | None
    changes: list[RecordedChange]
    concurrent: list[str]
    image: RecordedImage | None
    deliveries: list[RecordedDelivery]
    undoes: list[RecordedUndone]


class RecordedEdit(TypedDict):
    """Code changes Lens followed that no resolved request covers.

    Lens records them for the cells that hold a recorded change, and for a
    cell its code moved into: the changes made while no request was open, and
    those of requests that closed without resolving, which `serving` names.
    `actor` is the notebook file for changes marimo read from it, which serve
    no request, or None when the notebook's host did not say who made them.
    `startedAt` and `at` are its first and last change. `cellIds` are
    the current cells it changed, and `changes` follow the rules of
    `RecordedChange`, so a removed or rewritten edit names what changed it.
    """

    id: str
    channel: Literal["edit"]
    actor: RecordedActor | None
    startedAt: str
    at: str
    serving: list[str]
    cellIds: list[str]
    changes: list[RecordedChange]


class RecordedEvidence(TypedDict):
    """Why a cell holds its code, from a source beside the Lens record.

    `source` names it, such as `git`, and `id` is how to find it again,
    such as a commit hash. `actor` wrote the code at `at` and said
    `text`, such as a commit subject. `cellIds` holds the one cell it is
    about. `kind` is `wrote` when it wrote code the cell holds now, with
    `lines` the first and last of the one run of the cell's lines it wrote,
    or None for all of them. It is `replaced` when it changed the cell and none of what it
    wrote is left, with `lines` None. `request` is the Lens request it
    names, such as in a commit's `Lens-Request:` trailer, or None.
    """

    id: str
    channel: Literal["evidence"]
    source: str
    actor: RecordedActor
    at: str
    text: str
    cellIds: list[str]
    kind: Literal["wrote", "replaced"]
    lines: list[int] | None
    request: str | None


Coverage: TypeAlias = Literal["complete", "partial", "unreadable"]
"""How much of the record a read covered: `partial` when older lines lie beyond it."""


class CutComment(TypedDict):
    """One comment on a request's mark."""

    author: str
    text: str


class CutSnapshot(TypedDict):
    """The capture of a selection's image: its `status` and pixel size.

    `status` is `pending` until the browser captures the image,
    `available`, `outdated` when the mark moved after the capture, or
    `failed`. `width` and `height` are None without a captured image.
    """

    status: Literal["pending", "available", "outdated", "failed"]
    width: int | None
    height: int | None


class CutSelection(TypedDict):
    """What a selection request points at, as its mark shows it.

    `lines` is where a code target's selected lines are in its cell's code
    now, `[start, end]`, or None when the target selects no lines or they
    are gone. `domHint` is the element under the mark, or None.
    """

    target: Target
    lines: list[int] | None
    domHint: dict[str, object] | None
    description: TargetDescription
    snapshot: CutSnapshot


class CutRequest(TypedDict):
    """An open request as a cut names it.

    `part` is what a selection request pointed at, and `selection` the
    selection itself, both None for a chat request.
    """

    id: str
    label: str | None
    channel: Literal["selection", "chat"]
    author: RecordedActor | None
    note: str
    cellIds: list[str]
    part: RecordedPart | None
    selection: CutSelection | None
    comments: list[CutComment]


CutRelation: TypeAlias = Literal[
    "same-part", "other-part", "uncertain", "same-producer", "upstream"
]
"""How an earlier row stands to the request a cut is about.

- `same-part`: an earlier selection on one of the request's cells sat on
  the request's part: the same authored output and part identities, or,
  without either, the same value or whole output of one cell in another
  rendering, or the same element of the same rendering.
- `other-part`: an earlier selection on one of the request's cells sat on
  another part: another authored output, another value, another part identity
  in the same output, the code beside the output, or another element of the
  same rendering.
- `uncertain`: Lens cannot place the row. It is an earlier selection on
  one of the request's cells with an output or a part identity on one side
  only. It is a value beside a value or an output that may hold it, or a
  target that draws on several values in another rendering. It is one whose
  element matched by text alone or by path alone: two rows can read alike,
  and a row can move. It is also a row the record keeps on these cells that
  the snapshot's dataflow does not connect to them.
- `same-producer`: the row pointed at or changed one of the request's cells
  and names no part to compare, as a chat request or an edit does.
- `upstream`: the row pointed at or changed only cells upstream of the
  request's cells.
"""


class CutEarlierRequest(RecordedRequest):
    """A recorded request as a cut lists it, with its `relation` to the cut's request.

    `relation` is None when the cut's request names no cells.
    """

    relation: CutRelation | None


CutCellState: TypeAlias = Literal[
    "idle", "stale", "failed", "queued", "running", "disabled", "unrun"
]
"""How far a cell's output reflects its code and inputs. `unrun` is a cell no kernel ran."""


class CutCell(TypedDict):
    """One cell the brief names.

    `defines` and `reads` are the names the cell's current code binds and
    reads, from the host's analysis of the notebook or from marimo's graph
    while the kernel holds that code, and None when neither describes it.
    `withheld` is true when the host withholds the cell's source.
    `lines` is the first and last line of the cell in the notebook file, or
    None when Lens did not read the file. `state` is how far the output of
    one of the request's cells or a cell upstream reflects its code, and None
    for the other cells.
    """

    id: str
    name: str | None
    defines: list[str] | None
    reads: list[str] | None
    withheld: bool
    lines: list[int] | None
    state: CutCellState | None


class CutStep(TypedDict):
    """One cell of a request's dataflow.

    `distance` is 0 for the request's own cells and counts dependency steps
    upstream from them. `parents` lists the cell's direct parents in the
    current notebook, `[]` for a cell with none, or None when Lens cannot
    tell them, which ends the walk upstream at that cell. `readBy` lists
    the cells outside the dataflow that read it, which a change to it also
    reruns.
    """

    id: str
    distance: int
    parents: list[str] | None
    readBy: list[str]


class CutMark(TypedDict):
    """A mark an agent left on the request's cells or upstream.

    `text` narrows it to the element of the output that shows that text.
    """

    label: str
    author: str
    cellIds: list[str]
    text: str | None
    note: str
    comments: int


class CutMutator(TypedDict):
    """A cell outside a request's dataflow that changes in place objects the dataflow reads.

    `names` names those objects.
    """

    id: str
    names: list[str]


class CutOtherRequest(TypedDict):
    """Another open request, as the brief lists it."""

    id: str
    label: str | None
    channel: Literal["selection", "chat"]
    note: str


class CutReader(TypedDict):
    """Who reads a cut's brief, which names the calls that reader makes to fetch more.

    `kind` is `lens` for a live Lens, `file` for the notebook-file Lens
    that `marimo_lens.files.read()` returns, and `cli` for
    `marimo-lens context`. `image` is the absolute path of the image file
    `marimo-lens context --image` read, and None for the other readers.
    """

    kind: Literal["lens", "file", "cli"]
    image: str | None


class Cut(TypedDict):
    """What Lens knows about one open request, which the brief renders.

    `cells` holds, in notebook order, the cells the brief names: the
    request's cells and every cell upstream, the cells that read them or
    change their objects in place, a DOM target's sources, and the cells of
    the earlier requests, evidence, and marks the cut keeps. `unavailable`
    says why Lens could not read the notebook, or is None.
    `dataflow` holds the request's cells and every cell upstream of them,
    nearest first. `mutates` lists, in notebook order, each cell outside
    the dataflow that changes in place an object the dataflow reads.
    `earlier` holds the recorded requests on those cells, oldest
    first, each with its `relation` to the request, and `coverage` says how
    much of the record Lens read for them. `evidence` holds what sources such
    as Git say about those cells, `marks` the agents' marks on them, `checks` the
    findings about the request, and `others` the other open requests.
    `reader` names who reads the brief, so the cut renders the calls that
    reader makes.
    """

    request: CutRequest
    cells: list[CutCell]
    unavailable: str | None
    dataflow: list[CutStep]
    mutates: list[CutMutator]
    earlier: list[CutEarlierRequest]
    coverage: Coverage
    evidence: list[RecordedEvidence]
    marks: list[CutMark]
    checks: list[Diagnostic]
    others: list[CutOtherRequest]
    reader: CutReader


class Diagnostic(TypedDict):
    """One finding from `lens.check()`, shaped like a marimo lint diagnostic.

    `code` and `name` identify the rule, such as `LV001` and
    `stale-output`. `severity` is `warning` when the evidence an agent
    or analyst relies on is wrong, and `info` when it is only older or
    incomplete. `cellId` names the current cell the finding is about, and
    `requestId` the selection or recorded request, when there is one.
    """

    code: str
    name: str
    severity: Literal["warning", "info"]
    message: str
    cellId: str | None
    requestId: str | None
