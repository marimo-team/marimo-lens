------------------------------ MODULE NoteCommit ------------------------------
EXTENDS Naturals
CONSTANTS ReplyAfterConflict, WaitForReply, NoteWithSelection
VARIABLES phase, wire, revision, visible, expected, replyRevision, attempt,
          accepted, sameNote, edits, drawn, creating, held, shown, losses
kernel == <<revision, held, creating, edits>>
trait == <<visible, shown>>
vars == <<phase, wire, revision, visible, expected, replyRevision, attempt,
          accepted, sameNote, edits, drawn, creating, held, shown, losses>>

\* A person has a note editor open on a selection drawn in this view, or on a
\* request the kernel holds, whose saved text the draft can match.
\* `held` is "no", "empty" for a request without its note, "open" for a request
\* made earlier, or "noted" once the kernel took this note. `shown` is the
\* view's copy.
Init == /\ phase = "editor" /\ wire = "none" /\ revision = 0 /\ visible = 0 /\ expected = 0
        /\ replyRevision = 0 /\ attempt = 0 /\ accepted = FALSE /\ sameNote \in BOOLEAN /\ edits = 0
        /\ drawn \in BOOLEAN /\ creating = (drawn /\ ~NoteWithSelection) /\ losses = 0
        /\ held = (IF drawn THEN "no" ELSE "open") /\ shown = (IF drawn THEN "no" ELSE "open")

\* packages/widget/src/selection/selection-actions.ts `saveNote`. Done queues a committing put.
\* A drawing's put creates the selection with its note.
Save == /\ phase = "editor" /\ phase' = "queued"
        /\ UNCHANGED <<wire, kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* packages/widget/src/selection/revisioned-mutations.ts `useRevisionedMutations` and
\* packages/widget/src/anywidget/client.ts `LensProtocolClient.createSelection` and `saveNote`.
Send == /\ phase = "queued" /\ phase' = "sent" /\ wire' = "put"
        /\ expected' = visible /\ attempt' = attempt + 1
        /\ UNCHANGED <<kernel, trait, replyRevision, accepted, sameNote, drawn, losses>>

\* The host refuses the message, as marimo's model does when its server is unreachable.
Undelivered == /\ phase = "queued" /\ phase' = "error"
               /\ UNCHANGED <<wire, kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* Creating the selection when the person releases the pointer, before its note exists.
HandleCreate == /\ creating /\ creating' = FALSE /\ held' = "empty" /\ revision' = revision + 1
                /\ UNCHANGED <<phase, wire, trait, expected, replyRevision, attempt, accepted, sameNote, edits, drawn, losses>>

\* packages/marimo-lens/src/marimo_lens/_core/selection/state.py `activate_selection`. Another activation advances the revision.
OtherWrite == /\ edits < 2 /\ edits' = edits + 1 /\ revision' = revision + 1
              /\ UNCHANGED <<phase, wire, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, creating, held, losses>>

\* packages/widget/src/anywidget/model.ts `useLensModel`. A delivered trait can coalesce intervening revisions.
Publish == /\ visible < revision /\ visible' = revision /\ shown' = held
           /\ UNCHANGED <<phase, wire, kernel, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* packages/marimo-lens/src/marimo_lens/_core/services/session.py `LensSession.put_selection`. The kernel
\* checks the revision under its lock, however long after the send it gets there.
Handle == /\ wire = "put"
          /\ IF expected = revision
             THEN /\ wire' = "accepted" /\ accepted' = TRUE /\ held' = "noted"
                  /\ revision' = revision + 1 /\ replyRevision' = revision + 1
             ELSE /\ wire' = "rejected" /\ replyRevision' = revision /\ UNCHANGED <<accepted, held, revision>>
          /\ UNCHANGED <<phase, trait, expected, attempt, sameNote, edits, drawn, creating, losses>>

\* packages/widget/src/anywidget/client.ts `LensProtocolClient.#acceptResponse`. The matching response resolves or rejects the put.
Reply == /\ phase = "sent" /\ wire \in {"accepted", "rejected"} /\ wire' = "none"
         /\ phase' = IF wire = "accepted" THEN "sync" ELSE "conflict"
         /\ UNCHANGED <<kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* A closed connection drops the reply. The host sends the state again when it reconnects.
LoseReply == /\ losses = 0 /\ losses' = 1
             /\ phase = "sent" /\ wire \in {"accepted", "rejected"} /\ wire' = "none"
             /\ UNCHANGED <<phase, kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn>>

\* A deadline on the reply, which says nothing about the put the kernel still has.
Deadline == /\ ~WaitForReply /\ phase = "sent" /\ phase' = "error"
            /\ UNCHANGED <<wire, kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* packages/widget/src/selection/conflict.ts `answerTo`. The state moved past the revision the put
\* named, so the put applied or the kernel refuses it when it gets there. Only this put creates a
\* drawing's selection, so the state that holds one settles it. Any other put goes out again.
\* The 5 seconds it waits let a reply on its way arrive first.
Superseded == /\ phase = "sent" /\ visible > expected /\ wire \notin {"accepted", "rejected"}
              /\ IF drawn /\ shown = "noted"
                 THEN /\ phase' = "settled" /\ UNCHANGED <<wire, expected, attempt>>
                 ELSE /\ wire' = "put" /\ expected' = visible /\ attempt' = attempt + 1 /\ UNCHANGED phase
              /\ UNCHANGED <<kernel, trait, replyRevision, accepted, sameNote, drawn, losses>>

\* packages/widget/src/selection/revisioned-mutations.ts `useRevisionedMutations`. Retry after the conflicting trait arrives.
ConflictSynced == /\ phase = "conflict" /\ visible >= replyRevision
                  /\ IF ~ReplyAfterConflict /\ sameNote /\ ~drawn
                     THEN /\ phase' = "settled" /\ UNCHANGED <<wire, expected, attempt>>
                     ELSE /\ phase' = "sent" /\ wire' = "put" /\ expected' = visible /\ attempt' = attempt + 1
                  /\ UNCHANGED <<kernel, trait, replyRevision, accepted, sameNote, drawn, losses>>

\* packages/widget/src/selection/revisioned-mutations.ts `useRevisionedMutations`. The response and its trait have both arrived.
Synced == /\ phase = "sync" /\ visible >= replyRevision /\ phase' = "settled"
          /\ UNCHANGED <<wire, kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* packages/widget/src/selection/conflict.ts `waitForRevision`. The required trait missed the synchronization deadline.
SyncTimeout == /\ phase \in {"sync", "conflict"} /\ visible < replyRevision /\ phase' = "error"
               /\ UNCHANGED <<wire, kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* packages/widget/src/selection/state.ts `noteSaveSucceeded` drops the draft and closes the editor.
Close == /\ phase = "settled" /\ phase' = "saved"
         /\ UNCHANGED <<wire, kernel, trait, expected, replyRevision, attempt, accepted, sameNote, drawn, losses>>

\* packages/widget/src/selection/state.ts `uiReducer`. The model ends at the outcome of this click.
Done == /\ phase \in {"error", "saved"} /\ UNCHANGED vars
Settle == Send \/ ConflictSynced \/ Synced \/ Close
Answer == Reply \/ LoseReply
Next == Save \/ Settle \/ Undelivered \/ HandleCreate \/ OtherWrite \/ Publish \/ Handle \/ Answer
        \/ Deadline \/ Superseded \/ SyncTimeout \/ Done
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(Settle)        \* The mounted view runs the queued promise continuations.
        /\ WF_vars(Handle)        \* A busy kernel gets to the queued put once its cell ends.
        /\ WF_vars(Answer)        \* The reply arrives or its connection drops it.
        /\ WF_vars(Publish)       \* The host delivers the state, again after a reconnect.
        /\ WF_vars(Superseded)    \* answerTo compares revisions while it waits.
        /\ WF_vars(SyncTimeout)   \* waitForRevision polls until the trait arrives or its deadline expires.

\* Reporting a successful save means the kernel accepted the committing put.
SavedImpliesCommit == phase = "saved" => accepted
\* A drawing never becomes a request without the note the person committed.
NoEmptyRequest == held # "empty"
\* An error is final: the kernel does not save the note after the editor reported it.
ErrorIsFinal == phase = "error" => wire # "put"
\* Done ends in a saved note or an error, even when the connection drops a reply.
DoneSettles == (phase = "queued") ~> (phase \in {"saved", "error"})
===============================================================================
