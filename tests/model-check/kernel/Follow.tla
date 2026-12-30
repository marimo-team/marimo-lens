------------------------------ MODULE Follow ------------------------------
CONSTANT GuardStream
VARIABLES active, stopping, callback, document
vars == <<active, stopping, callback, document>>

\* _core/services/runtime.py `LensRuntime.follow`. The first Lens follows a live notebook.
Init == active = "old" /\ stopping = FALSE /\ callback = "idle" /\ document = "old"

\* _adapters/marimo_host/stream.py `Follower._send`. A loss is ready on the old thread.
StartLost == /\ callback = "idle"
             /\ (active = "old" \/ stopping) /\ callback' = "entered"
             /\ UNCHANGED <<active, stopping, document>>

\* _core/services/runtime.py `LensRuntime.unfollow`. Release the runtime lock before stop.
Unfollow == /\ active = "old" /\ active' = "none" /\ stopping' = TRUE
            /\ UNCHANGED <<callback, document>>

\* _core/services/runtime.py `LensRuntime.follow`. The second Lens opens its stream.
Follow == /\ active = "none" /\ active' = "new"
          /\ UNCHANGED <<stopping, callback, document>>

\* _core/services/runtime.py `LensRuntime.take`. First Reset from the new stream.
Reset == /\ active = "new" /\ active' = "ready" /\ document' = "new"
         /\ UNCHANGED <<stopping, callback>>

\* _core/services/runtime.py `LensRuntime.follow`. Accept the event under the runtime lock.
DeliverLost == /\ callback = "entered" /\ callback' = "done"
               /\ document' = IF GuardStream /\ active # "old" THEN document ELSE "lost"
               /\ UNCHANGED <<active, stopping>>

\* _adapters/marimo_host/stream.py `Follower.stop`. The first stream returns after its callback in this schedule.
Stop == /\ stopping = TRUE /\ callback # "entered" /\ stopping' = FALSE
        /\ UNCHANGED <<active, callback, document>>

\* _adapters/marimo_host/stream.py `Follower._follow`. Wait for the next event.
Wait == active = "ready" /\ stopping = FALSE /\ callback # "entered" /\ UNCHANGED vars

Next == StartLost \/ Unfollow \/ Follow \/ Reset \/ DeliverLost \/ Stop \/ Wait
Spec == Init /\ [][Next]_vars
\* The runtime holds the document of the stream the current Lens follows.
\* _core/services/runtime.py `LensRuntime` and development_docs/ports.md (NotebookStream)
CurrentDocument == active = "ready" => document = "new"
=============================================================================
