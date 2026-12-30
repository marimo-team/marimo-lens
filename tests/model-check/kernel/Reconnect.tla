------------------------------ MODULE Reconnect ------------------------------
EXTENDS Naturals, Sequences
CONSTANTS MaxChanges, MaxRestarts, GuardOlder, GuardRestart, KeepAhead
VARIABLES host, served, link, reset, events, held, shown, live, ahead, epoch, reading, began,
          read, lines, dropped, failed
vars == <<host, served, link, reset, events, held, shown, live, ahead, epoch, reading, began,
          read, lines, dropped, failed>>

\* A document is <<lifetime, version>>: the host makes change n of a catalog entry at version n,
\* and a restart serves the notebook as a new entry whose versions count from 0 again. Lens
\* compares versions alone, as `Continuity.observe` does. An edit line is <<from, to>>, for a cell
\* that holds a recorded change.
Ver(d) == d[2]
Before(a, b) == a[1] < b[1] \/ (a[1] = b[1] /\ a[2] < b[2])

\* _core/services/runtime.py `LensRuntime.follow`. The stream is live at version 0, and
\* `served` is the lifetime of the entry the follower's endpoint names.
Init == /\ host = <<0, 0>> /\ served = 0 /\ link = "live" /\ reset = <<0, 0>> /\ events = <<>>
        /\ held = <<0, 0>> /\ shown = TRUE /\ live = TRUE /\ ahead = FALSE /\ epoch = 0
        /\ reading = "idle" /\ began = 0 /\ read = <<0, 0>> /\ lines = <<>> /\ dropped = FALSE
        /\ failed = FALSE

\* The host makes a change. Once the follower reached `ready`, the stream queues it behind
\* the Reset. While the connection is down, the stream sends nothing.
Change == /\ Ver(host) < MaxChanges /\ host' = <<host[1], Ver(host) + 1>>
          /\ events' = IF link = "lost" THEN events ELSE Append(events, host')
          /\ UNCHANGED <<served, link, reset, held, shown, live, ahead, epoch, reading, began,
                         read, lines, dropped, failed>>

\* The host restarts and lists the notebook under a new ID, whose versions start over. A
\* restart while connected first ends the connection, which is `Drop`.
Restart == /\ host[1] < MaxRestarts /\ link = "lost" /\ host' = <<host[1] + 1, 0>>
           /\ UNCHANGED <<served, link, reset, events, held, shown, live, ahead, epoch, reading,
                          began, read, lines, dropped, failed>>

\* _core/services/runtime.py `LensRuntime._document` with a live `DocumentChanged`.
\* `Continuity.observe` ignores an older version.
Deliver == /\ link = "live" /\ events # <<>>
           /\ events' = Tail(events)
           /\ IF Ver(Head(events)) >= Ver(held)
              THEN /\ lines' = IF Head(events) # held THEN Append(lines, <<held, Head(events)>>)
                                                      ELSE lines
                   /\ held' = Head(events) /\ ahead' = FALSE
              ELSE UNCHANGED <<lines, held, ahead>>
           /\ UNCHANGED <<host, served, link, reset, shown, live, epoch, reading, began, read,
                          dropped, failed>>

\* _adapters/marimo_host/stream.py `Follower` delivers `Lost`, and `Continuity.lost` ends
\* the epoch. A resume replays what the connection missed, so queued events go.
Drop == /\ link = "live" /\ ~dropped
        /\ link' = "lost" /\ live' = FALSE /\ shown' = FALSE /\ epoch' = epoch + 1
        /\ events' = <<>> /\ dropped' = TRUE
        /\ UNCHANGED <<host, served, reset, held, ahead, reading, began, read, lines, failed>>

\* `Follower._run` gets a 404 for the notebook ID it followed, forgets the endpoint, locates
\* the new one, and delivers `Lost(restarted=True)`: `Continuity.lost` ends `ahead`.
Forget == /\ link = "lost" /\ served # host[1] /\ served' = host[1]
          /\ shown' = FALSE /\ epoch' = epoch + 1 /\ ahead' = (~GuardRestart /\ ahead)
          /\ UNCHANGED <<host, link, reset, events, held, live, reading, began, read, lines,
                         dropped, failed>>

\* _adapters/marimo_host/stream.py `Replica.take` at `ready` builds the Reset from the host's
\* document then. The follower delivers it later, after the runtime lock is free.
Ready == /\ link = "lost" /\ served = host[1] /\ link' = "ready" /\ reset' = host
         /\ UNCHANGED <<host, served, events, held, shown, live, ahead, epoch, reading, began,
                        read, lines, dropped, failed>>

\* _core/services/runtime.py `LensRuntime._document` with `Reset`, through `Continuity.observe`.
\* The Reset restores live and ends the epoch. A Reset older than a document Lens read during
\* the loss keeps that document: the stream delivers the changes between them next.
TakeReset ==
    /\ link = "ready" /\ link' = "live" /\ live' = TRUE /\ shown' = TRUE /\ epoch' = epoch + 1
    /\ ahead' = FALSE
    /\ IF GuardOlder /\ ahead /\ Ver(reset) < Ver(held)
       THEN UNCHANGED <<held, lines>>
       ELSE /\ lines' = IF reset # held THEN Append(lines, <<held, reset>>) ELSE lines
            /\ held' = reset
    /\ UNCHANGED <<host, served, reset, events, reading, began, read, dropped, failed>>

\* _core/services/runtime.py `LensRuntime.catch_up` keeps the epoch before it reads.
Begin == /\ reading = "idle" /\ reading' = "begun" /\ began' = epoch
         /\ UNCHANGED <<host, served, link, reset, events, held, shown, live, ahead, epoch, read,
                        lines, dropped, failed>>

\* `NotebookStream.read_now` returns the host's document on a connection of its own. The
\* endpoint the follower forgot answers 404, which is `Fail`.
Snap == /\ reading = "begun" /\ served = host[1] /\ reading' = "read" /\ read' = host
        /\ UNCHANGED <<host, served, link, reset, events, held, shown, live, ahead, epoch,
                       began, lines, dropped, failed>>

\* `LensRuntime.catch_up` with a read that raised. During a loss it sets aside the document a
\* read supplied, through `Continuity.lost`, which keeps `ahead`: the stream did not restart.
\* One such loss bounds the search, since each one ends an epoch.
Fail == /\ reading = "begun" /\ reading' = "idle"
        /\ IF began = epoch /\ ~live /\ shown /\ ~failed
           THEN /\ epoch' = epoch + 1 /\ shown' = FALSE /\ ahead' = (KeepAhead /\ ahead)
                /\ failed' = TRUE
           ELSE UNCHANGED <<epoch, shown, ahead, failed>>
        /\ UNCHANGED <<host, served, link, reset, events, held, live, began, read, lines,
                       dropped>>

\* `LensRuntime.catch_up` under the lock. A Lost or Reset since `Begin` drops the read, and
\* `Continuity.observe` ignores an older version. While the stream is lost, the read's changes
\* are a gap, and Lens holds a document the stream has not shown.
TakeRead == /\ reading = "read" /\ reading' = "idle"
            /\ IF began = epoch /\ Ver(read) >= Ver(held)
               THEN /\ lines' = IF read # held THEN Append(lines, <<held, read>>) ELSE lines
                    /\ held' = read /\ ahead' = ~live /\ shown' = TRUE
               ELSE UNCHANGED <<lines, held, ahead, shown>>
            /\ UNCHANGED <<host, served, link, reset, events, live, epoch, began, read, dropped,
                           failed>>

Next == Change \/ Restart \/ Deliver \/ Drop \/ Forget \/ Ready \/ TakeReset \/ Begin \/ Snap
        \/ Fail \/ TakeRead
Spec == Init /\ [][Next]_vars

\* Each edit line records a change the host made: the host's document only moves forward.
\* _core/services/runtime.py `LensRuntime._gap`
Forward == \A i \in 1..Len(lines) : Before(lines[i][1], lines[i][2])
\* Each edit line starts from the code the previous one left.
Chained == \A i \in 1..Len(lines) : lines[i][1] = IF i = 1 THEN <<0, 0>> ELSE lines[i - 1][2]
\* Once the live stream delivered what it queued, Lens holds the host's document.
CaughtUp == link = "live" /\ events = <<>> => held = host
=============================================================================
