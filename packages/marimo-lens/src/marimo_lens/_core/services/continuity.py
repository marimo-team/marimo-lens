"""Order notebook observations across live streams and independent reads."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from ..notebook.document import Document

Observation = Literal["reset", "live", "read"]


@dataclass(frozen=True, slots=True)
class Continuity:
    """The latest snapshot and the stream that can explain changes to it.

    A direct read can provide a baseline during a disconnect. Only a stream
    reset restores continuity. An epoch ends on loss or reset, invalidating
    reads that began before that boundary.

    `ahead` says `last` came from a direct read during a disconnect, so
    the stream has not shown it. The stream builds its reset when it
    reconnects, and a read on another connection can return a later
    document before the runtime takes that reset. A loss that restarts the
    stream's versions ends `ahead`, since the next reset's version
    compares with no read before that loss.
    """

    last: Document | None = None
    unavailable: str | None = "Lens has not reached the notebook's host"
    live: bool = False
    epoch: int = 0
    ahead: bool = False

    @property
    def document(self) -> Document | None:
        return self.last if self.unavailable is None else None

    def lost(self, reason: str, *, restarted: bool = False) -> Continuity:
        return Continuity(
            self.last,
            reason,
            live=False,
            epoch=self.epoch + 1,
            ahead=self.ahead and not restarted,
        )

    def analyzed(self, document: Document) -> Continuity:
        held = self.document
        if held is None or held.etag is None or held.etag != document.etag:
            return self
        return replace(self, last=replace(held, analysis=document.analysis))

    def observe(self, document: Document, source: Observation) -> Continuity:
        """Ignore a delayed revision. A fresh stream can restart its sequence.

        A reset older than the document a read took during the disconnect
        restores continuity and keeps that document, and the stream delivers
        the changes between the two next.
        """

        held = self.last
        reset = source == "reset"
        older = (
            held is not None
            and held.version is not None
            and document.version is not None
            and document.version < held.version
        )
        if older and not reset:
            return self
        if older and self.ahead:
            return Continuity(
                last=held, unavailable=None, live=True, epoch=self.epoch + 1
            )
        if (
            held is not None
            and held.etag is not None
            and held.etag == document.etag
            and document.analysis is None
        ):
            document = replace(document, analysis=held.analysis)
        live = reset or self.live
        return Continuity(
            last=document,
            unavailable=None,
            live=live,
            epoch=self.epoch + int(reset),
            ahead=source == "read" and not live,
        )

    def followed(self) -> Continuity:
        """A new stream follows the notebook, so its versions compare with no earlier read."""

        return replace(self, ahead=False)
