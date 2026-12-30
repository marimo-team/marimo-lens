----------------------------- MODULE Continuity -----------------------------
EXTENDS Naturals, Sequences
CONSTANTS GuardLost, GuardSettle
VARIABLES link, held, host, events, seen, claimed, waiting, lines, reading, read, crossed,
          resumed
vars == <<link, held, host, events, seen, claimed, waiting, lines, reading, read, crossed,
          resumed>>

\* Changes in host order. "saved" is the notebook file's and "agent" the agent's for the open
\* request, both while the stream is live. "gap" and "late" are made while it is lost, and
\* "after" is the file's after it resumes.
Rank == [saved |-> 1, agent |-> 1, gap |-> 2, late |-> 2, after |-> 3]
Lost == {"gap", "late"}

\* _core/services/runtime.py `LensRuntime.follow`. One request is open and the stream is live.
\* Every change is to one cell that holds a recorded change, whose edits the writer keeps.
\* `held` is _core/services/continuity.py `Continuity.live`: the stream explains changes to the document.
Init == /\ link = "live" /\ held = TRUE /\ host = {} /\ events = <<>> /\ seen = {} /\ claimed = {}
        /\ waiting = {} /\ lines = <<>> /\ reading = FALSE /\ read = {} /\ crossed = FALSE
        /\ resumed = FALSE

\* The host takes a change and queues its event while the stream is live.
Change(edit) == /\ link = "live" /\ edit \notin host
                /\ host' = host \cup {edit} /\ events' = Append(events, edit)
                /\ UNCHANGED <<link, held, seen, claimed, waiting, lines, reading, read, crossed,
                               resumed>>
Save == ~resumed /\ Change("saved")
AgentEdit == ~resumed /\ Change("agent")
After == resumed /\ Change("after")

\* _core/services/runtime.py `LensRuntime._document`. An agent's change counts for the
\* open request. The file's waits in `_edits` as an edit line of its own.
Deliver == /\ link = "live" /\ events # <<>>
           /\ seen' = seen \cup {Head(events)} /\ events' = Tail(events)
           /\ claimed' = IF Head(events) = "agent" THEN claimed \cup {"agent"} ELSE claimed
           /\ waiting' = IF Head(events) = "agent" THEN waiting ELSE waiting \cup {Head(events)}
           /\ UNCHANGED <<link, held, host, lines, reading, read, crossed, resumed>>

\* _core/services/runtime.py `LensRuntime._flush` and _core/services/store.py `RecordStore.edit`.
\* A completed run writes the waiting lines.
Run == /\ link = "live" /\ events = <<>> /\ waiting # {}
       /\ lines' = Append(lines, waiting) /\ waiting' = {}
       /\ UNCHANGED <<link, held, host, events, seen, claimed, reading, read, crossed, resumed>>

\* _adapters/marimo_host/stream.py `Follower` delivers `Lost`, and
\* _core/services/continuity.py `Continuity.lost` ends the epoch. Events the host had not sent yet arrive in the next `Reset`.
Drop == /\ link = "live" /\ ~resumed /\ link' = "lost" /\ held' = FALSE /\ events' = <<>>
        /\ crossed' = TRUE
        /\ UNCHANGED <<host, seen, claimed, waiting, lines, reading, read, resumed>>

LostEdit == \E edit \in Lost :
                /\ link = "lost" /\ edit \notin host /\ host' = host \cup {edit}
                /\ UNCHANGED <<link, held, events, seen, claimed, waiting, lines, reading, read,
                               crossed, resumed>>

\* _core/services/runtime.py `LensRuntime._gap`. Changes the stream did not show become one
\* line that names no actor and that no open request claims, after the lines that waited.
Gap(changes) ==
    /\ lines' = IF changes = {} THEN lines
                ELSE Append(IF GuardSettle /\ waiting # {} THEN Append(lines, waiting) ELSE lines,
                            changes)
    /\ waiting' = IF changes # {} /\ GuardSettle THEN {} ELSE waiting

\* _core/services/runtime.py `LensRuntime.take` with `Reset`. Only a Reset restores `Continuity.live`.
Resume == /\ link = "lost" /\ link' = "live" /\ held' = TRUE /\ resumed' = TRUE
          /\ seen' = host /\ crossed' = TRUE
          /\ Gap(host \ seen)
          /\ UNCHANGED <<host, events, claimed, reading, read>>

\* _core/services/runtime.py `LensRuntime.catch_up`. Opening or resolving a request reads the
\* host's document now, on a connection of its own that works while the stream is lost.
ReadNow == /\ ~reading /\ reading' = TRUE /\ read' = host /\ crossed' = FALSE
           /\ UNCHANGED <<link, held, host, events, seen, claimed, waiting, lines, resumed>>

\* _core/services/runtime.py `LensRuntime.catch_up`. A loss or Reset since the read drops it,
\* and a document older than the one held changes nothing. While the stream is lost, the read
\* records a gap, and `Continuity.observe` keeps Lens lost until the stream's `Reset`. Otherwise its changes
\* count for the open request as changes with no known actor.
TakeRead == /\ reading /\ reading' = FALSE
            /\ IF ~crossed /\ seen \subseteq read
               THEN /\ seen' = read
                    /\ IF held
                       THEN /\ claimed' = claimed \cup (read \ seen)
                            /\ UNCHANGED <<held, waiting, lines>>
                       ELSE /\ Gap(read \ seen) /\ held' = ~GuardLost
                            /\ UNCHANGED claimed
               ELSE UNCHANGED <<held, seen, claimed, waiting, lines>>
            /\ UNCHANGED <<link, host, events, read, crossed, resumed>>

Next == Save \/ AgentEdit \/ After \/ Deliver \/ Run \/ Drop \/ LostEdit \/ Resume
        \/ ReadNow \/ TakeRead
Spec == Init /\ [][Next]_vars

\* No open request claims a change the stream did not show live.
\* _core/services/runtime.py `LensRuntime._gap` and development_docs/request-record.md
GapUnclaimed == claimed \cap Lost = {}
\* The record keeps edit lines in host order, so each line starts from the code the previous one left.
\* _core/services/runtime.py `LensRuntime._release`
HostOrder == \A i, j \in 1..Len(lines) :
                 i < j => \A a \in lines[i], b \in lines[j] : Rank[a] <= Rank[b]
=============================================================================
