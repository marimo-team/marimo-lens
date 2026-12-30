"""Apply one browser command to a Lens session and build its response."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..._core.errors import Rejection
from ..._core.schema.model import dump_model
from ..._core.services.session import LensSession
from .protocol.codec import success_response
from .protocol.messages import (
    AcknowledgeMarkCommand,
    ActivateSelectionCommand,
    ChooseAgentCommand,
    ClientCommand,
    DeleteSelectionCommand,
    GetImageCommand,
    GetRelatedCommand,
    PutSelectionCommand,
    ReadRequestCommand,
    ReopenSelectionCommand,
    SetStandingCommand,
    StopRecordCommand,
)
from .related import related_payload


def execute(
    session: LensSession,
    command: ClientCommand,
    buffers: Sequence[bytes | bytearray | memoryview],
) -> tuple[dict[str, Any], tuple[bytes, ...]]:
    """Run `command` against `session` and return the response and its buffers.

    Raises:
        Rejection: The session refused the change.
        LensError: The session cannot apply the command now.
    """

    match command:
        case PutSelectionCommand(payload=payload):
            state, committed = session.put_selection(
                payload.selection,
                image_action=payload.image_action,
                expected_revision=payload.expected_revision,
                image=buffers[0] if payload.image_action == "replace" else None,
                commit=payload.commit,
            )
            return success_response(
                request_id=command.request_id,
                revision=state.revision,
                payload={"selection": dump_model(committed)},
            ), ()
        case GetImageCommand(payload=payload):
            data = session.image(payload.sha256)
            return success_response(
                request_id=command.request_id,
                revision=session.state.revision,
                payload={"sha256": payload.sha256},
            ), (data,)
        case GetRelatedCommand(payload=payload):
            found = (
                session.cut(payload.selection_id, evidence=False)
                if any(
                    record.id == payload.selection_id
                    for record in session.state.request_records()
                )
                else None
            )
            if found is None:
                raise Rejection(
                    "selection_not_found",
                    "Lens has no open selection request with this ID.",
                )
            return success_response(
                request_id=command.request_id,
                revision=session.state.revision,
                payload={"related": related_payload(payload.selection_id, found)},
            ), ()
        case ChooseAgentCommand(payload=payload):
            session.choose_agent(payload.agent_id)
            return success_response(
                request_id=command.request_id, revision=session.state.revision
            ), ()
        case ReadRequestCommand(payload=payload):
            session.read_reply(payload.opening)
            return success_response(
                request_id=command.request_id, revision=session.state.revision
            ), ()
        case SetStandingCommand(payload=payload):
            session.set_standing(payload.request_id, payload.opening, payload.standing)
            return success_response(
                request_id=command.request_id, revision=session.state.revision
            ), ()
        case StopRecordCommand():
            session.stop_writing()
            return success_response(
                request_id=command.request_id, revision=session.state.revision
            ), ()
        case ActivateSelectionCommand(payload=payload):
            selection_id = payload.selection_id
            state = session.activate_selection(
                selection_id, expected_revision=payload.expected_revision
            )
        case DeleteSelectionCommand(payload=payload):
            selection_id = payload.selection_id
            state = session.delete_selection(
                selection_id, expected_revision=payload.expected_revision
            )
        case AcknowledgeMarkCommand(payload=payload):
            selection_id = payload.selection_id
            state = session.acknowledge_mark(
                selection_id, expected_revision=payload.expected_revision
            )
        case ReopenSelectionCommand(payload=payload):
            selection_id = payload.selection_id
            state = session.reopen_selection(
                selection_id,
                opening=payload.opening,
                document=payload.document(),
                expected_revision=payload.expected_revision,
            )
    return success_response(
        request_id=command.request_id,
        revision=state.revision,
        payload={"selectionId": selection_id},
    ), ()
