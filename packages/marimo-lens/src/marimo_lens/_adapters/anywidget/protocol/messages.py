"""Commands, responses, and events of the Lens browser protocol."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self, TypeAlias, cast

from pydantic import (
    Field,
    TypeAdapter,
    model_validator,
)
from pydantic_core import PydanticCustomError

from ...._core.bounds import (
    MAX_TRAIL_STEPS,
    AttentionDuration,
    AttentionLabel,
    AttentionText,
    CellId,
    DomSelectorText,
    ErrorCode,
    Identifier,
    NonEmptyErrorText,
    RequestId,
    RevealText,
    Revision,
    Sha256,
)
from ...._core.record.resolved import AskingDocument
from ...._core.schema.model import TransportModel
from ...._core.schema.selection import (
    ImageAction,
    OutputCaptureImage,
    SelectionInput,
    SelectionLabel,
    SelectionTarget,
)

COMMAND_PROTOCOL = "marimo-lens.command"

RESPONSE_PROTOCOL = "marimo-lens.response"

EVENT_PROTOCOL = "marimo-lens.event"

PROTOCOL_VERSION = 35

ProtocolVersion: TypeAlias = Annotated[
    int,
    Field(
        strict=True,
        ge=PROTOCOL_VERSION,
        le=PROTOCOL_VERSION,
    ),
]


class PutSelectionPayload(TransportModel):
    selection: SelectionInput
    expected_revision: Revision
    image_action: ImageAction
    # The analyst saved the selection's note, which sends its request to an agent.
    commit: bool

    @model_validator(mode="after")
    def image_action_matches_snapshot(self) -> Self:
        status = self.selection.snapshot.status
        if self.image_action == "replace" and status != "available":
            raise PydanticCustomError(
                "invalid_image_action",
                "Replacing a selection image requires available snapshot metadata",
            )
        if self.image_action == "clear" and status not in {"pending", "failed"}:
            raise PydanticCustomError(
                "invalid_image_action",
                "Clearing a selection image requires pending or failed metadata",
            )
        return self


class DocumentPayload(TransportModel):
    """The browser document a view renders in, with the stable keys its host gave it."""

    document_id: Identifier
    document_path: DomSelectorText
    view_key: Identifier | None = None
    source_key: Identifier | None = None
    host_page: Literal[True] | None = None

    def document(self) -> AskingDocument:
        named = self.model_dump(
            by_alias=True,
            exclude_none=True,
            include=set(DocumentPayload.model_fields),
        )
        return cast(AskingDocument, named)


class SelectionMutationPayload(TransportModel):
    selection_id: Identifier
    expected_revision: Revision


class ReopenSelectionPayload(SelectionMutationPayload, DocumentPayload):
    """Reopen a recorded selection in the asking document, which names its view and source."""

    opening: Identifier


class ImageRequestPayload(TransportModel):
    sha256: Sha256


class ReadRequestPayload(TransportModel):
    opening: Identifier


class CommandBase(TransportModel):
    protocol: Literal["marimo-lens.command"]
    version: ProtocolVersion
    request_id: RequestId


class PutSelectionCommand(CommandBase):
    type: Literal["selection.put"]
    payload: PutSelectionPayload


class ActivateSelectionCommand(CommandBase):
    type: Literal["selection.activate"]
    payload: SelectionMutationPayload


class DeleteSelectionCommand(CommandBase):
    type: Literal["selection.delete"]
    payload: SelectionMutationPayload


class AcknowledgeMarkCommand(CommandBase):
    type: Literal["selection.acknowledge"]
    payload: SelectionMutationPayload


class ReopenSelectionCommand(CommandBase):
    type: Literal["selection.reopen"]
    payload: ReopenSelectionPayload


class ReadRequestCommand(CommandBase):
    type: Literal["request.read"]
    payload: ReadRequestPayload


class SetStandingPayload(TransportModel):
    request_id: Identifier
    opening: Identifier
    standing: Literal["confirmed", "withdrawn"] | None


class SetStandingCommand(CommandBase):
    type: Literal["standing.set"]
    payload: SetStandingPayload


AgentId: TypeAlias = RequestId


class ChooseAgentPayload(TransportModel):
    agent_id: AgentId | None


class ChooseAgentCommand(CommandBase):
    type: Literal["agent.choose"]
    payload: ChooseAgentPayload


class StopRecordPayload(TransportModel):
    pass


class StopRecordCommand(CommandBase):
    """Write nothing more to disk in this kernel, and keep the record in memory."""

    type: Literal["record.stop"]
    payload: StopRecordPayload


class GetImageCommand(CommandBase):
    type: Literal["image.get"]
    payload: ImageRequestPayload


class RelatedPayload(TransportModel):
    selection_id: Identifier


class GetRelatedCommand(CommandBase):
    type: Literal["related.get"]
    payload: RelatedPayload


ClientCommand: TypeAlias = Annotated[
    PutSelectionCommand
    | ActivateSelectionCommand
    | DeleteSelectionCommand
    | AcknowledgeMarkCommand
    | ReopenSelectionCommand
    | GetImageCommand
    | GetRelatedCommand
    | ReadRequestCommand
    | SetStandingCommand
    | ChooseAgentCommand
    | StopRecordCommand,
    Field(discriminator="type"),
]


class CaptureView(TransportModel):
    """One live browser view, which a page load or a remount replaces."""

    view_id: Identifier


class CaptureViewIdentity(CaptureView, DocumentPayload):
    """A ready view, with the document it renders in and its stable keys."""


class OutputCapturePayload(CaptureView):
    """The cell to capture, addressed to the one view that captures it."""

    output_cell_id: CellId


class OutputCaptureCommand(CommandBase):
    type: Literal["output.capture"]
    payload: OutputCapturePayload


class OutputCaptureFailurePayload(CaptureView):
    output_cell_id: CellId


class OutputCaptureSuccessPayload(OutputCaptureFailurePayload):
    image: OutputCaptureImage


class ErrorDetail(TransportModel):
    code: ErrorCode
    message: NonEmptyErrorText


class CaptureResponseBase(TransportModel):
    protocol: Literal["marimo-lens.response"]
    version: ProtocolVersion
    request_id: RequestId
    revision: Revision


class OutputCaptureSuccess(CaptureResponseBase):
    ok: Literal[True]
    payload: OutputCaptureSuccessPayload

    @model_validator(mode="after")
    def image_identifies_request(self) -> Self:
        if self.payload.image.id != f"image:{self.request_id}":
            raise PydanticCustomError(
                "invalid_image",
                "Cell capture image id must identify its request",
            )
        return self


class OutputCaptureFailure(CaptureResponseBase):
    ok: Literal[False]
    payload: OutputCaptureFailurePayload
    error: ErrorDetail


OutputCaptureResponse: TypeAlias = Annotated[
    OutputCaptureSuccess | OutputCaptureFailure,
    Field(discriminator="ok"),
]


class CaptureReadyEvent(TransportModel):
    protocol: Literal["marimo-lens.event"]
    version: ProtocolVersion
    type: Literal["output.capture.ready"]
    payload: CaptureViewIdentity


class CaptureUnreadyEvent(TransportModel):
    protocol: Literal["marimo-lens.event"]
    version: ProtocolVersion
    type: Literal["output.capture.unready"]
    payload: CaptureView


CaptureBrowserMessage: TypeAlias = Annotated[
    CaptureReadyEvent | CaptureUnreadyEvent,
    Field(discriminator="type"),
]


class CaptureAnnounceEvent(TransportModel):
    """Ask every view that can capture to send its ready event again."""

    protocol: Literal["marimo-lens.event"] = EVENT_PROTOCOL
    version: ProtocolVersion = PROTOCOL_VERSION
    type: Literal["output.capture.announce"] = "output.capture.announce"


class CellAttentionAddress(TransportModel):
    kind: Literal["cell"]
    cell_id: CellId


class SelectionAttentionAddress(TransportModel):
    """An open selection, with the label and target it had when attention was sent.

    The browser finds the output through `target`, so a reveal sent just
    before `resolve()` still finds it once the selection closed.
    """

    kind: Literal["selection"]
    selection_id: Identifier
    revision: Revision
    label: SelectionLabel
    target: SelectionTarget


AttentionAddress: TypeAlias = Annotated[
    CellAttentionAddress | SelectionAttentionAddress,
    Field(discriminator="kind"),
]


class TrailStep(TransportModel):
    address: AttentionAddress
    label: AttentionLabel | None = None
    message: RevealText | None = None


class Trail(TransportModel):
    id: Identifier
    steps: Annotated[list[TrailStep], Field(min_length=1, max_length=MAX_TRAIL_STEPS)]
    duration_ms: AttentionDuration | None = None


class AttentionRevealEvent(TransportModel):
    protocol: Literal["marimo-lens.event"] = EVENT_PROTOCOL
    version: ProtocolVersion = PROTOCOL_VERSION
    type: Literal["attention.reveal"] = "attention.reveal"
    payload: Trail


class TrailStopPayload(TransportModel):
    trail_id: Identifier


class AttentionTrailStopEvent(TransportModel):
    protocol: Literal["marimo-lens.event"] = EVENT_PROTOCOL
    version: ProtocolVersion = PROTOCOL_VERSION
    type: Literal["attention.trail.stop"] = "attention.trail.stop"
    payload: TrailStopPayload


class AttentionActivityStartPayload(TransportModel):
    activity_id: Identifier
    address: AttentionAddress | None = None
    duration_ms: AttentionDuration | None = None
    label: AttentionLabel | None = None
    message: AttentionText | None = None


class AttentionActivityStartEvent(TransportModel):
    protocol: Literal["marimo-lens.event"] = EVENT_PROTOCOL
    version: ProtocolVersion = PROTOCOL_VERSION
    type: Literal["attention.activity.start"] = "attention.activity.start"
    payload: AttentionActivityStartPayload


class AttentionActivityStopPayload(TransportModel):
    activity_id: Identifier


class AttentionActivityStopEvent(TransportModel):
    protocol: Literal["marimo-lens.event"] = EVENT_PROTOCOL
    version: ProtocolVersion = PROTOCOL_VERSION
    type: Literal["attention.activity.stop"] = "attention.activity.stop"
    payload: AttentionActivityStopPayload


class SuccessResponse(TransportModel):
    protocol: Literal["marimo-lens.response"] = RESPONSE_PROTOCOL
    version: ProtocolVersion = PROTOCOL_VERSION
    request_id: RequestId
    ok: Literal[True] = True
    revision: Revision
    payload: dict[str, Any]


class FailureResponse(TransportModel):
    protocol: Literal["marimo-lens.response"] = RESPONSE_PROTOCOL
    version: ProtocolVersion = PROTOCOL_VERSION
    request_id: RequestId
    ok: Literal[False] = False
    revision: Revision
    payload: dict[str, Any]
    error: ErrorDetail


COMMAND_ADAPTER = TypeAdapter(ClientCommand)

CAPTURE_RESPONSE_ADAPTER = TypeAdapter(OutputCaptureResponse)

CAPTURE_BROWSER_EVENT_ADAPTER = TypeAdapter(CaptureBrowserMessage)
