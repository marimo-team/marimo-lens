------------------------------ MODULE Capture ------------------------------
EXTENDS Naturals
CONSTANTS GuardAddressed, GuardFromAddressed
VARIABLES ready, record, commands, replies, asked, worked, returned, next
vars == <<ready, record, commands, replies, asked, worked, returned, next>>

\* The notebook editor and a page both render the cell. An image names the view that drew it.
Views == {"notebook", "page"}
Captures == {1, 2}
Idle == [req |-> 0, view |-> "none", status |-> "idle", image |-> "none"]

Init == /\ ready = {} /\ record = Idle /\ commands = {} /\ replies = {}
        /\ asked = {} /\ worked = {} /\ returned = {} /\ next = 1

\* packages/widget/src/anywidget/output-capture-transport.ts `register` announces the view, and
\* _adapters/anywidget/capture.py `OutputCaptureSlot.view_ready` tracks it.
Ready(v) == /\ v \notin ready /\ ready' = ready \cup {v}
            /\ UNCHANGED <<record, commands, replies, asked, worked, returned, next>>

\* `OutputCaptureSlot.view_released`. A closing view fails the capture it was making, and a
\* reply it already sent stays in flight.
Release(v) == /\ v \in ready /\ ready' = ready \ {v}
              /\ record' = IF record.view = v /\ record.status = "pending"
                           THEN [record EXCEPT !.status = "failed"]
                           ELSE record
              /\ UNCHANGED <<commands, replies, asked, worked, returned, next>>

\* `OutputCaptureSlot.image` chooses one ready view under the lock, then sends a command that
\* names it. Every view hears the command.
Start(v) == /\ next \in Captures /\ record.status = "idle" /\ v \in ready
            /\ record' = [req |-> next, view |-> v, status |-> "pending", image |-> "none"]
            /\ commands' = commands \cup {<<next, v>>}
            /\ asked' = asked \cup {<<next, v>>}
            /\ next' = next + 1
            /\ UNCHANGED <<ready, replies, worked, returned>>

\* `OutputCaptureTransport.accept` runs a command only in the view it names.
Capture(c, w) == /\ c \in commands /\ w \in ready /\ <<c[1], w>> \notin worked
                 /\ (GuardAddressed => c[2] = w)
                 /\ worked' = worked \cup {<<c[1], w>>}
                 /\ replies' = replies \cup {<<c[1], w>>}
                 /\ UNCHANGED <<ready, record, commands, asked, returned, next>>

\* `OutputCaptureSlot.accept_response` takes the reply to the pending request from the view it
\* addressed. Replies arrive in any order, and one may answer an earlier request.
Accept(r) == /\ r \in replies /\ record.status = "pending" /\ r[1] = record.req
             /\ (GuardFromAddressed => r[2] = record.view)
             /\ record' = [record EXCEPT !.status = "image", !.image = r[2]]
             /\ replies' = replies \ {r}
             /\ UNCHANGED <<ready, commands, asked, worked, returned, next>>

\* `OutputCaptureSlot._read`. The poll returns the image or raises the failure, and frees the slot.
Read == /\ record.status \in {"image", "failed"}
        /\ returned' = IF record.status = "image"
                       THEN returned \cup {<<record.view, record.image>>}
                       ELSE returned
        /\ record' = Idle
        /\ UNCHANGED <<ready, commands, replies, asked, worked, next>>

Next == \/ \E v \in Views : Ready(v) \/ Release(v) \/ Start(v)
        \/ \E c \in commands, w \in Views : Capture(c, w)
        \/ \E r \in replies : Accept(r)
        \/ Read
Spec == Init /\ [][Next]_vars

\* The caller gets the rendering of the view the capture chose.
\* _adapters/anywidget/capture.py `OutputCaptureSlot.accept_response`
IntendedView == \A r \in returned : r[1] = r[2]
\* Only the chosen view rasterizes the output.
\* packages/widget/src/anywidget/output-capture-transport.ts `accept`
ChosenWork == worked \subseteq asked
=============================================================================
