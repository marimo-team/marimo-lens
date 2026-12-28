----------------------------- MODULE AttentionQueue -----------------------------
EXTENDS Naturals, Sequences
CONSTANTS WakeOnTrailStop, KeepTrailVisible, ResumeWork
VARIABLES queue, revision, scheduled, showing, watched, trail, work
vars == <<queue, revision, scheduled, showing, watched, trail, work>>

Init == /\ queue = <<>> /\ revision = 0 /\ scheduled = FALSE /\ showing = "none" /\ watched = "unseen"
        /\ trail = FALSE /\ work = FALSE

\* packages/widget/src/transient/use-target-attention.ts `useTargetAttention`.
\* Any one arrival can be watched, including a second event of the same kind.
Receive(kind) ==
    /\ \E watch \in BOOLEAN:
          /\ (watch => watched = "unseen")
          /\ queue' = Append(queue, [kind |-> kind, watched |-> watch])
          /\ watched' = IF watch THEN "queued" ELSE watched
    /\ scheduled' = TRUE /\ UNCHANGED <<revision, showing, trail, work>>

\* packages/widget/src/transient/use-target-attention.ts `useTargetAttention`. Both arrivals share the queue bound.
ReceiveTrail == Len(queue) < 2 /\ Receive("trail")
ReceiveActivity == Len(queue) < 2 /\ Receive("activity")

\* packages/widget/src/anywidget/model.ts `useLensModel` and packages/widget/src/transient/use-target-attention.ts `useTargetAttention`.
PublishTrait ==
    /\ revision = 0 /\ revision' = 1 /\ scheduled' = TRUE
    /\ UNCHANGED <<queue, showing, watched, trail, work>>

Ready(event) == event.kind = "activity" \/ revision = 1
KeepActivity(event) == event.kind = "activity"
KeepTrail(event) == event.kind = "trail"

ContainsWatched(events) == \E i \in 1..Len(events): events[i].watched

\* packages/widget/src/transient/use-target-attention.ts `useTargetAttention`. End the matching presentation.
StopTrail ==
    /\ queue' = SelectSeq(queue, KeepActivity)
    /\ watched' = IF ContainsWatched(SelectSeq(queue, KeepTrail)) THEN "cancelled" ELSE watched
    /\ trail' = FALSE /\ UNCHANGED work
    /\ showing' = IF showing # "trail" THEN showing
                  ELSE IF ResumeWork /\ work THEN "activity" ELSE "none"
    /\ scheduled' = (WakeOnTrailStop \/ scheduled) /\ UNCHANGED revision

\* packages/widget/src/transient/use-target-attention.ts `useTargetAttention`.
StopActivity ==
    /\ queue' = SelectSeq(queue, KeepTrail)
    /\ watched' = IF ContainsWatched(SelectSeq(queue, KeepActivity)) THEN "cancelled" ELSE watched
    /\ work' = FALSE /\ UNCHANGED trail
    /\ showing' = IF showing = "activity" THEN "none" ELSE showing
    /\ scheduled' = TRUE /\ UNCHANGED revision

ReadyCount == IF Len(queue) = 0 THEN 0
              ELSE IF ~Ready(Head(queue)) THEN 0
              ELSE IF Len(queue) = 1 THEN 1
              ELSE IF Ready(queue[2]) THEN 2 ELSE 1
ReadyPrefix == SubSeq(queue, 1, ReadyCount)

\* packages/widget/src/transient/use-target-attention.ts `useTargetAttention`.
\* The controller receives the ready prefix in order. A Trail keeps the page
\* while an activity waits for it to end. StopActivity also covers expiry.
Flush ==
    /\ scheduled
    /\ watched' = IF ContainsWatched(ReadyPrefix) THEN "delivered" ELSE watched
    /\ trail' = (trail \/ \E i \in 1..ReadyCount: KeepTrail(queue[i]))
    /\ work' = (work \/ \E i \in 1..ReadyCount: KeepActivity(queue[i]))
    /\ showing' = IF ReadyCount = 0 THEN showing
                  ELSE IF KeepTrailVisible /\ trail' THEN "trail" ELSE queue[ReadyCount].kind
    /\ queue' = SubSeq(queue, ReadyCount + 1, Len(queue))
    /\ scheduled' = FALSE /\ UNCHANGED revision

Next == ReceiveTrail \/ ReceiveActivity \/ Flush \/ StopTrail \/ StopActivity \/ PublishTrait
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(Flush)  \* React runs a scheduled effect while the view stays mounted.

\* A ready event at the head of the queue has a scheduled effect to present it.
ReadyEventWillRun == IF Len(queue) = 0 THEN TRUE ELSE Ready(Head(queue)) => scheduled
\* Delivery to the controller is independent of how long a person keeps a Trail open.
ReadyEventDelivered == ContainsWatched(ReadyPrefix) ~> (watched \in {"delivered", "cancelled"})
TrailHasPriority == trail => showing = "trail"
WorkShowsAfterTrail == work /\ ~trail => showing = "activity"
=================================================================================
