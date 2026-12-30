------------------------------ MODULE Outbox ------------------------------
EXTENDS Naturals
CONSTANTS GuardOutcome, GuardCleanup, Worker, DrainAtRelease
VARIABLES opening, queued, sent, failed, phase, batch, carry, closed, due, notice
vars == <<opening, queued, sent, failed, phase, batch, carry, closed, due, notice>>

\* One saved request and one chosen agent. _core/services/outbox.py `Outbox.commit`
\* `Outbox._introduce` carries no request and changes none of these variables.
Init == /\ opening = "first" /\ queued = 1 /\ sent = 0 /\ failed = 0 /\ due = TRUE
        /\ notice = IF Worker THEN "idle" ELSE "scheduled"
        /\ phase = "idle" /\ batch = 0 /\ carry = FALSE /\ closed = FALSE

\* _core/services/session.py `LensSession.resolve`
Resolve == /\ opening = "first" /\ opening' = "closed"
           /\ UNCHANGED <<queued, sent, failed, phase, batch, carry, closed, due, notice>>

\* _core/services/session.py `LensSession.reopen_selection`
Reopen == /\ opening = "closed" /\ opening' = "opening"
          /\ UNCHANGED <<queued, sent, failed, phase, batch, carry, closed, due, notice>>

\* _core/services/session.py `LensSession.reopen_selection` and _core/services/outbox.py `Outbox.commit`
CommitReopen == /\ notice = "idle" /\ opening = "opening" /\ opening' = "again"
                /\ queued' = 2 /\ due' = TRUE /\ notice' = IF Worker THEN "idle" ELSE "scheduled"
                /\ UNCHANGED <<sent, failed, phase, batch, carry, closed>>

\* _core/services/outbox.py `Outbox.choose`. A pick makes failed work due again.
Choose == /\ notice = "idle" /\ queued # 0 /\ due' = TRUE
          /\ notice' = IF Worker THEN "idle" ELSE "scheduled"
          /\ UNCHANGED <<opening, queued, sent, failed, phase, batch, carry, closed>>

\* _core/services/outbox.py `Outbox._changes`. A synchronous caller inspects the deadline.
CheckDue == /\ notice = "scheduled" /\ notice' = IF due THEN "calling" ELSE "idle"
            /\ UNCHANGED <<opening, queued, sent, failed, phase, batch, carry, closed, due>>

\* _core/services/outbox.py `Outbox.flush`. An overlapping flush returns to its caller.
Busy == /\ notice = "calling" /\ phase # "idle" /\ notice' = "idle"
        /\ UNCHANGED <<opening, queued, sent, failed, phase, batch, carry, closed, due>>

\* _core/services/outbox.py `Outbox.flush`. A worker or synchronous caller claims the flush.
Acquire == /\ phase = "idle" /\ ((Worker /\ due) \/ notice = "calling")
           /\ phase' = "snapshot" /\ notice' = "idle"
           /\ UNCHANGED <<opening, queued, sent, failed, batch, carry, closed, due>>

\* _core/services/outbox.py `Outbox._flush`
Snapshot == /\ phase = "snapshot" /\ phase' = "inspect" /\ batch' = queued
            /\ due' = FALSE /\ UNCHANGED <<opening, queued, sent, failed, carry, closed, notice>>

\* _core/services/outbox.py `Outbox._flush`. Both lookups take the runtime lock separately.
CheckOpen == /\ phase = "inspect" /\ phase' = "inspectClosed"
             /\ carry' = (batch # 0 /\ opening # "closed")
             /\ UNCHANGED <<opening, queued, sent, failed, batch, closed, due, notice>>

\* _core/services/outbox.py `Outbox._flush`
CheckClosed == /\ phase = "inspectClosed" /\ phase' = "cleanup"
               /\ closed' = (opening = "closed" /\ batch # 0)
               /\ UNCHANGED <<opening, queued, sent, failed, batch, carry, due, notice>>

\* _core/services/outbox.py `Outbox._flush`. A stale closed check can race a reopen.
Cleanup == /\ phase = "cleanup" /\ phase' = IF carry THEN "sending" ELSE IF closed THEN "callbacks" ELSE "release"
           /\ queued' = IF closed /\ (~GuardCleanup \/ batch = queued) THEN 0 ELSE queued
           /\ UNCHANGED <<opening, sent, failed, batch, carry, closed, due, notice>>

\* _core/services/outbox.py `Outbox._flush`. The host can take the message or refuse it.
Send == /\ phase = "sending" /\ phase' = "success" /\ sent' = batch
        /\ UNCHANGED <<opening, queued, failed, batch, carry, closed, due, notice>>
\* _core/services/outbox.py `Outbox._flush`. A refused send has no host message ID.
Refuse == /\ phase = "sending" /\ phase' = "failure"
          /\ UNCHANGED <<opening, queued, sent, failed, batch, carry, closed, due, notice>>

\* _core/services/outbox.py `Outbox._flush`. A refusal becomes visible when its opening still owns the delivery.
\* The earlier continuation decision samples due work before delivery callbacks return.
Finish == /\ phase \in {"success", "failure"}
          /\ failed' = IF phase = "failure" /\ queued = batch THEN batch ELSE failed
          /\ queued' = IF phase = "success" /\ (~GuardOutcome \/ queued = batch)
                       THEN 0 ELSE queued
          /\ phase' = IF ~DrainAtRelease /\ ~Worker /\ phase = "success" /\ due /\ queued' # 0
                      THEN "snapshot" ELSE "callbacks"
          /\ UNCHANGED <<opening, sent, batch, carry, closed, due, notice>>

\* _core/services/outbox.py `Outbox._flush`. User callbacks can hold the calling thread.
CallbacksReturned == /\ phase = "callbacks" /\ phase' = "release"
                     /\ UNCHANGED <<opening, queued, sent, failed, batch, carry, closed, due, notice>>

\* _core/services/outbox.py `Outbox.flush`. Recheck the deadline under the condition lock.
Release == /\ phase = "release"
           /\ phase' = IF ~Worker /\ DrainAtRelease /\ due THEN "snapshot" ELSE "idle"
           /\ UNCHANGED <<opening, queued, sent, failed, batch, carry, closed, due, notice>>

\* _core/services/outbox.py `Outbox._run` and `Outbox._changes`. Even an empty batch consumes its deadline.
Wait == phase = "idle" /\ notice = "idle" /\ ~due /\ UNCHANGED vars
AdvanceFlush == Snapshot \/ CheckOpen \/ CheckClosed \/ Cleanup \/ Send \/ Refuse \/ Finish \/ Release
Next == CheckDue \/ Busy \/ Resolve \/ Reopen \/ CommitReopen \/ Choose \/ Acquire \/ AdvanceFlush
        \/ CallbacksReturned \/ Wait
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(CheckDue \/ Busy \/ Acquire)  \* The caller checks its deadline or the worker wakes when due.
        /\ WF_vars(AdvanceFlush)  \* Local flush steps run in order. The marimo send returns or raises.

\* A committed reopening stays queued until the host takes its message.
\* _core/services/outbox.py and _core/services/session.py `LensSession.reopen_selection`
ReopenRetained == opening = "again" => (queued = 2 \/ sent = 2)
\* A due synchronous commit has a caller to drain it before returning.
\* _core/services/outbox.py `Outbox` and _core/services/outbox.py `Outbox.flush`
SynchronousCommitOwned ==
    (~Worker /\ due /\ opening = "again" /\ queued = 2) => (phase # "idle" \/ notice # "idle")
CallbacksReturn == (phase = "callbacks") ~> (phase = "release")
\* Resolution ends the first opening. The reopened request has its own delivery.
CommitDelivered ==
    CallbacksReturn =>
        /\ (opening = "first") ~> (opening # "first" \/ sent = 1 \/ failed = 1)
        /\ (opening = "again") ~> (sent = 2 \/ failed = 2)
=============================================================================
