----------------------------- MODULE NoteConflict -----------------------------
EXTENDS Naturals
\* One view edits the note of one request while another view, an agent, and
\* the kernel change the same request. Notes are "base", the note the editor
\* opened with, "mine", the analyst's draft, and "theirs", another view's note.
\* Openings 1 and 2 stand for the request before and after a resolve and reopen.
CONSTANTS KeepDraft, CheckSeen
Notes == {"base", "mine", "theirs"}
VARIABLES note, opening, open, revision, writes,
          shownNote, shownOpening, shownOpen, visible,
          editor, draft, typed, baseNote, baseOpening,
          phase, clicks, attempt, expected, replyRevision, sent, seenNote, seenOpening,
          accepted, blind
kernel == <<note, opening, open, revision, writes>>
trait == <<shownNote, shownOpening, shownOpen, visible>>
view == <<editor, draft, typed, baseNote, baseOpening>>
save == <<phase, clicks, attempt, expected, replyRevision, sent, seenNote, seenOpening, accepted, blind>>
vars == <<kernel, trait, view, save>>

Init == /\ note = "base" /\ opening = 1 /\ open = TRUE /\ revision = 0 /\ writes = {}
        /\ shownNote = "base" /\ shownOpening = 1 /\ shownOpen = TRUE /\ visible = 0
        /\ editor = "open" /\ draft = "base" /\ typed = FALSE
        /\ baseNote = "base" /\ baseOpening = 1
        /\ phase = "idle" /\ clicks = 0 /\ attempt = 0 /\ expected = 0 /\ replyRevision = 0
        /\ sent = "base" /\ seenNote = "base" /\ seenOpening = 1
        /\ accepted = FALSE /\ blind = FALSE

\* packages/widget/src/selection/draft.ts `writtenDraft`. The editor is read-only
\* while the note's mutation runs and once its request closed.
Type == /\ editor = "open" /\ phase \in {"idle", "error"} /\ ~typed /\ shownOpen
        /\ draft' = "mine" /\ typed' = TRUE
        /\ UNCHANGED <<kernel, trait, editor, baseNote, baseOpening, save>>

\* packages/widget/src/selection/selection-actions.ts `saveNote`. Done passes the
\* draft and the note and opening the editor shows.
Done == /\ editor = "open" /\ phase \in {"idle", "error"} /\ clicks < 2 /\ shownOpen
        /\ phase' = "queued" /\ clicks' = clicks + 1 /\ attempt' = 0 /\ accepted' = FALSE
        /\ sent' = draft /\ seenNote' = shownNote /\ seenOpening' = shownOpening
        /\ UNCHANGED <<kernel, trait, view, expected, replyRevision, blind>>

\* packages/widget/src/selection/selection-actions.ts `saveNote` run. It reads
\* the latest trait, and with CheckSeen refuses a request whose note or opening
\* changed since Done. A note the person left as it was sends what the request holds.
Run(next) ==
    IF ~shownOpen \/ (CheckSeen /\ typed /\ (shownNote # seenNote \/ shownOpening # seenOpening))
    THEN /\ phase' = "error" /\ UNCHANGED <<attempt, expected, sent>>
    ELSE /\ phase' = "sent" /\ expected' = visible /\ attempt' = next
         /\ sent' = IF CheckSeen /\ ~typed THEN shownNote ELSE sent

\* packages/widget/src/selection/revisioned-mutations.ts `useRevisionedMutations`.
Send == /\ phase = "queued" /\ Run(1)
        /\ UNCHANGED <<kernel, trait, view, clicks, replyRevision, seenNote, seenOpening, accepted, blind>>

\* Another view commits its own note: `LensSession.put_selection`.
OtherNote == /\ open /\ "note" \notin writes /\ writes' = writes \cup {"note"}
             /\ note' = "theirs" /\ revision' = revision + 1
             /\ UNCHANGED <<opening, open, trait, view, save>>

\* An agent resolves the request: `LensSession.resolve`.
Resolve == /\ open /\ "resolve" \notin writes /\ writes' = writes \cup {"resolve"}
           /\ open' = FALSE /\ revision' = revision + 1
           /\ UNCHANGED <<note, opening, trait, view, save>>

\* Another view reopens it with its recorded note: `LensSession.reopen_selection`.
Reopen == /\ ~open /\ open' = TRUE /\ opening' = 2 /\ revision' = revision + 1
          /\ UNCHANGED <<note, writes, trait, view, save>>

\* Another view activates another request: `activate_selection`.
Unrelated == /\ "other" \notin writes /\ writes' = writes \cup {"other"} /\ revision' = revision + 1
             /\ UNCHANGED <<note, opening, open, trait, view, save>>

\* packages/widget/src/anywidget/model.ts `useLensModel`. A trait carries the
\* latest state and can coalesce revisions. The editor closes when its request
\* closes (`noteInProgress`), unless it holds text the person wrote.
Publish ==
    /\ visible < revision
    /\ shownNote' = note /\ shownOpening' = opening /\ shownOpen' = open /\ visible' = revision
    /\ IF editor = "open" /\ ~open /\ ~typed
       THEN /\ editor' = "closed" /\ UNCHANGED <<draft, typed, baseNote, baseOpening>>
       ELSE IF editor = "closed" \/ (note = shownNote /\ opening = shownOpening)
       THEN UNCHANGED view
       ELSE IF ~KeepDraft
       \* The editor's key holds the note, so a new note remounts it with that note.
       THEN IF note # shownNote
            THEN /\ draft' = note /\ baseNote' = note /\ baseOpening' = opening
                 /\ UNCHANGED <<editor, typed>>
            ELSE UNCHANGED view
       \* An untouched draft follows the note. A draft the analyst wrote stays.
       ELSE IF ~typed
       THEN /\ draft' = note /\ baseNote' = note /\ baseOpening' = opening
            /\ UNCHANGED <<editor, typed>>
       ELSE UNCHANGED view
    /\ UNCHANGED <<kernel, save>>

\* packages/marimo-lens/src/marimo_lens/_core/services/session.py `LensSession.put_selection`.
Handle == /\ phase = "sent"
          /\ IF expected = revision
             THEN /\ phase' = "accepted" /\ accepted' = TRUE
                  /\ blind' = (blind \/ (sent # note /\ (note # seenNote \/ opening # seenOpening)))
                  /\ note' = sent /\ revision' = revision + 1 /\ replyRevision' = revision + 1
             ELSE /\ phase' = "rejected" /\ replyRevision' = revision
                  /\ UNCHANGED <<note, revision, accepted, blind>>
          /\ UNCHANGED <<opening, open, writes, trait, view, clicks, attempt, expected, sent, seenNote, seenOpening>>

\* packages/widget/src/anywidget/client.ts `LensProtocolClient.#acceptResponse`.
Reply == /\ phase \in {"accepted", "rejected"}
         /\ phase' = IF phase = "accepted" THEN "sync" ELSE "conflict"
         /\ UNCHANGED <<kernel, trait, view, clicks, attempt, expected, replyRevision, sent, seenNote, seenOpening, accepted, blind>>

\* `useRevisionedMutations` sends again once the conflicting trait arrives.
ConflictSynced == /\ phase = "conflict" /\ visible >= replyRevision /\ Run(attempt + 1)
                  /\ UNCHANGED <<kernel, trait, view, clicks, replyRevision, seenNote, seenOpening, accepted, blind>>

Synced == /\ phase = "sync" /\ visible >= replyRevision /\ phase' = "settled"
          /\ UNCHANGED <<kernel, trait, view, clicks, attempt, expected, replyRevision, sent, seenNote, seenOpening, accepted, blind>>

\* packages/widget/src/selection/conflict.ts `waitForRevision` missed its deadline.
SyncTimeout == /\ phase \in {"sync", "conflict"} /\ visible < replyRevision /\ phase' = "error"
               /\ UNCHANGED <<kernel, trait, view, clicks, attempt, expected, replyRevision, sent, seenNote, seenOpening, accepted, blind>>

\* packages/widget/src/selection/state.ts `noteSaveSucceeded` closes the editor.
Close == /\ phase = "settled" /\ phase' = "saved" /\ editor' = "closed"
         /\ UNCHANGED <<kernel, trait, draft, typed, baseNote, baseOpening, clicks, attempt, expected, replyRevision, sent, seenNote, seenOpening, accepted, blind>>

\* The model ends once the editor closed or its last click settled.
Rest == /\ phase \in {"idle", "saved", "error"} /\ UNCHANGED vars

Settle == Send \/ ConflictSynced \/ Synced \/ Close
Next == Type \/ Done \/ Settle \/ OtherNote \/ Resolve \/ Reopen \/ Unrelated \/ Publish
        \/ Handle \/ Reply \/ SyncTimeout \/ Rest
Spec == /\ Init /\ [][Next]_vars
        /\ WF_vars(Settle)       \* The mounted editor runs the queued promise continuations.
        /\ WF_vars(Handle)       \* A busy kernel gets to the queued put once its cell ends.
        /\ WF_vars(Reply)        \* The reply arrives. NoteCommit covers one that is lost.
        /\ WF_vars(Publish)      \* The host delivers the state.
        /\ WF_vars(SyncTimeout)  \* waitForRevision polls until the trait arrives or its deadline expires.

TypeOK == /\ {note, shownNote, draft, baseNote, sent, seenNote} \subseteq Notes
          /\ {opening, shownOpening, baseOpening, seenOpening} \subseteq {1, 2}
          /\ visible <= revision /\ revision <= 6 /\ attempt <= 5 /\ clicks <= 2

\* What the analyst typed stays in an open editor until a save closes it, also
\* when the request closes under it.
DraftKept == typed => draft = "mine" /\ (editor = "open" \/ phase = "saved")
\* A committing put replaces only the note and opening the editor showed at Done.
NoBlindOverwrite == ~blind
\* Reporting a successful save means the kernel accepted this click's put.
SavedImpliesCommit == phase = "saved" => accepted
\* Each Done ends saved or with an error the editor or the status reports.
DoneSettles == (phase = "queued") ~> (phase \in {"saved", "error"})
===============================================================================
