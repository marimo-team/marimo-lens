----------------------------- MODULE ViewChoice -----------------------------
EXTENDS FiniteSets
CONSTANTS GuardUnanswered, GuardHeard, GuardRevive, GuardNoGuess, GuardAsk
VARIABLES page, away, active, commands, announced, reply, reported,
          ready, unanswered, record, heard, guessed
vars == <<page, away, active, commands, announced, reply, reported,
          ready, unanswered, record, heard, guessed>>

\* Two page loads show the Lens under the same view and source keys, so each shows the
\* request. The analyst made the request in "a". "b" is a reload or a second tab.
Views == {"a", "b"}
Origin == "a"
\* A new capture makes every earlier request ID "old", so IDs stay fresh in a finite model.
Old(r) == IF r = "now" THEN "old" ELSE r
NoReply == [kind |-> "none", req |-> "none"]
Idle == [view |-> "none", kind |-> "none", status |-> "idle", heard |-> FALSE]

\* "a" is shown, and the kernel holds it ready when the analyst makes the request.
Init == /\ page = [v \in Views |-> IF v = Origin THEN "shown" ELSE "closed"]
        /\ away = {} /\ reported = FALSE
        /\ active = [v \in Views |-> "none"]
        /\ commands = [v \in Views |-> "none"]
        /\ announced = [v \in Views |-> "none"]
        /\ reply = [v \in Views |-> NoReply]
        /\ ready = {Origin} /\ unanswered = {} /\ record = Idle
        /\ heard = [v \in Views |-> FALSE] /\ guessed = FALSE

Kernel == <<ready, unanswered, record, heard, guessed>>

-----------------------------------------------------------------------------
\* The browser. packages/widget/src/anywidget/output-capture-transport.ts
\* Each view's socket carries its latest readiness change and its latest reply. "asked" is the
\* kernel's question on its way to the page. A ready the page already sent answers it too.

\* `register` and `connect` announce a new page load.
Open(v) == /\ page[v] = "closed"
           /\ page' = [page EXCEPT ![v] = "shown"]
           /\ announced' = [announced EXCEPT ![v] = "ready"]
           /\ UNCHANGED <<away, active, commands, reply, reported>> /\ UNCHANGED Kernel

\* `#pageHidden` aborts the active capture without a reply and withdraws the view as the
\* back-forward cache keeps the page. When the socket closes first, everything queued is lost,
\* the unready among it. One page leaves and comes back at most, by this or by `Freeze`.
Hide(v, sent) == /\ page[v] = "shown" /\ away = {}
                 /\ page' = [page EXCEPT ![v] = "hidden"] /\ away' = away \cup {v}
                 /\ active' = [active EXCEPT ![v] = "none"]
                 /\ commands' = [commands EXCEPT ![v] = "none"]
                 /\ announced' = [announced EXCEPT ![v] = IF sent THEN "unready" ELSE "none"]
                 /\ reply' = IF sent THEN reply ELSE [reply EXCEPT ![v] = NoReply]
                 /\ UNCHANGED reported /\ UNCHANGED Kernel

\* `#pageShown` announces the restored page under the same view ID.
Show(v) == /\ page[v] = "hidden"
           /\ page' = [page EXCEPT ![v] = "shown"]
           /\ announced' = [announced EXCEPT ![v] = "ready"]
           /\ UNCHANGED <<away, active, commands, reply, reported>> /\ UNCHANGED Kernel

\* A frozen or throttled page runs nothing and sends nothing, and keeps its socket.
Freeze(v) == /\ page[v] = "shown" /\ away = {}
             /\ page' = [page EXCEPT ![v] = "frozen"] /\ away' = away \cup {v}
             /\ UNCHANGED <<active, commands, announced, reply, reported>> /\ UNCHANGED Kernel

Resume(v) == /\ page[v] = "frozen"
             /\ page' = [page EXCEPT ![v] = "shown"]
             /\ UNCHANGED <<away, active, commands, announced, reply, reported>> /\ UNCHANGED Kernel

\* A reload or a closed tab runs `#pageHidden` and never comes back. A crash, a killed tab, or a
\* socket that closes first sends nothing, and loses what was queued.
Leave(v, sent) == /\ page[v] \in {"shown", "hidden", "frozen"}
                  /\ sent => page[v] = "shown"
                  /\ page' = [page EXCEPT ![v] = "gone"]
                  /\ active' = [active EXCEPT ![v] = "none"]
                  /\ commands' = [commands EXCEPT ![v] = "none"]
                  /\ announced' = [announced EXCEPT ![v] = IF sent THEN "unready" ELSE "none"]
                  /\ reply' = IF sent THEN reply ELSE [reply EXCEPT ![v] = NoReply]
                  /\ UNCHANGED <<away, reported>> /\ UNCHANGED Kernel

\* `accept` starts the capture addressed to this view. A newer capture aborts the active one,
\* which then sends nothing.
Receive(v) == /\ page[v] = "shown" /\ commands[v] # "none"
              /\ active' = [active EXCEPT ![v] = commands[v]]
              /\ commands' = [commands EXCEPT ![v] = "none"]
              /\ UNCHANGED <<page, away, announced, reply, reported>> /\ UNCHANGED Kernel

\* `accept` answers the kernel's question by announcing the view again.
Answer(v) == /\ page[v] = "shown" /\ announced[v] = "asked"
             /\ announced' = [announced EXCEPT ![v] = "ready"]
             /\ UNCHANGED <<page, away, active, commands, reply, reported>> /\ UNCHANGED Kernel

\* `#capture` replies with the image, or with the failure the page reports, such as its own
\* 15 second `capture_timeout`. At most one failure is reported.
Finish(v, ok) == /\ page[v] = "shown" /\ active[v] # "none" /\ reply[v] = NoReply
                 /\ ok \/ ~reported
                 /\ reported' = (reported \/ ~ok)
                 /\ reply' = [reply EXCEPT ![v] = [kind |-> IF ok THEN "image" ELSE "failure",
                                                    req |-> active[v]]]
                 /\ active' = [active EXCEPT ![v] = "none"]
                 /\ UNCHANGED <<page, away, commands, announced>> /\ UNCHANGED Kernel

-----------------------------------------------------------------------------
\* The kernel. packages/marimo-lens/src/marimo_lens/_adapters/anywidget/capture.py

\* `_ask` asks every view to announce itself, given what the sockets carry `now`. A page that
\* keeps its socket gets the question. Until one answers, `_answering` counts every ready view.
Ask(open, now) ==
    /\ unanswered' = open /\ heard' = [v \in Views |-> FALSE]
    /\ announced' = [v \in Views |-> IF now[v] = "none" /\ page[v] \in {"shown", "frozen"}
                                     THEN "asked" ELSE now[v]]

\* `_choose` picks among the views that answered, or among every ready view when none did.
\* With GuardNoGuess off, it routes to the newest matching view, as a naive reload fix would.
Pick(kind, S) ==
    IF S = {} THEN "none"
    ELSE IF ~GuardNoGuess /\ "b" \in S THEN "b"
    ELSE IF kind = "origin" /\ Origin \in S THEN Origin
    ELSE IF Cardinality(S) = 1 THEN CHOOSE v \in S : TRUE
    ELSE "ambiguous"
Counted == IF ready \ unanswered = {} THEN ready ELSE ready \ unanswered
Choose(kind) == Pick(kind, Counted)

\* `OutputCaptureSlot.image` starts a capture in the chosen view. "origin" passes the request,
\* as `cell_image(view=request)`, and "any" passes no view, or the key both pages carry.
Start(kind) == /\ record.status = "idle"
               /\ LET v == Choose(kind) IN
                  /\ v \in Views
                  /\ record' = [view |-> v, kind |-> kind, status |-> "pending", heard |-> FALSE]
                  /\ commands' = [w \in Views |-> IF w = v THEN "now" ELSE Old(commands[w])]
                  /\ heard' = [heard EXCEPT ![v] = FALSE]
                  /\ guessed' = (guessed \/ IF kind = "origin"
                                             THEN v # Origin /\ Origin \in ready \ unanswered
                                             ELSE (ready \ unanswered) \ {v} # {})
               /\ active' = [w \in Views |-> Old(active[w])]
               /\ reply' = [w \in Views |-> [reply[w] EXCEPT !.req = Old(@)]]
               /\ UNCHANGED <<page, away, announced, reported, ready, unanswered>>

\* `_raise_ambiguous` refuses a choice between pages that both count, and asks them again.
Refuse == /\ record.status = "idle" /\ Choose("any") = "ambiguous" /\ GuardAsk
          /\ Ask(ready, announced)
          /\ UNCHANGED <<page, away, active, commands, reply, reported, ready, record, guessed>>

\* The chosen page still owes the reply it can deliver. A page that will answer does so before
\* the 20 second deadline, which outlasts the page's own 15 second timeout.
Answering(v) == \/ reply[v].req = "now"
                \/ page[v] = "shown" /\ "now" \in {commands[v], active[v]}

\* `_expire` fails the capture at its deadline. A view that sent nothing since the command
\* loses its preference.
Expire == /\ record.status = "pending" /\ ~Answering(record.view)
          /\ record' = [record EXCEPT !.status = "failed"]
          /\ unanswered' = IF GuardUnanswered /\ (~GuardHeard \/ ~record.heard)
                           THEN unanswered \cup {record.view}
                           ELSE unanswered
          /\ UNCHANGED <<page, away, active, commands, announced, reply, reported>>
          /\ UNCHANGED <<ready, heard, guessed>>

\* Any message from a view shows it is live and restores its preference.
Revived(v) == IF GuardRevive THEN unanswered \ {v} ELSE unanswered

\* `view_ready` and `view_released`. A view that appears beside others makes the kernel ask,
\* since it may be a reload of one of them. Releasing the chosen view fails its capture.
Announce(v) ==
    LET taken == [announced EXCEPT ![v] = "none"] IN
    /\ announced[v] \in {"ready", "unready"}
    /\ IF announced[v] = "ready"
       THEN /\ ready' = ready \cup {v}
            /\ IF GuardAsk /\ v \notin ready /\ ready # {}
               THEN Ask(ready', taken)
               ELSE /\ announced' = taken /\ unanswered' = Revived(v)
                    /\ heard' = [heard EXCEPT ![v] = TRUE]
            /\ record' = IF record.view = v THEN [record EXCEPT !.heard = TRUE] ELSE record
       ELSE /\ announced' = taken
            /\ ready' = ready \ {v} /\ unanswered' = unanswered \ {v}
            /\ heard' = [heard EXCEPT ![v] = TRUE]
            /\ record' = IF record.view = v /\ record.status = "pending"
                         THEN [record EXCEPT !.status = "failed"] ELSE record
    /\ UNCHANGED <<page, away, active, commands, reply, reported, guessed>>

\* `accept_response` takes the reply to the pending capture from the view it addressed.
Respond(v) == /\ reply[v] # NoReply
              /\ reply' = [reply EXCEPT ![v] = NoReply]
              /\ heard' = [heard EXCEPT ![v] = TRUE]
              /\ unanswered' = IF v \in ready THEN Revived(v) ELSE unanswered
              /\ record' = IF record.view # v THEN record
                           ELSE IF record.status = "pending" /\ reply[v].req = "now"
                           THEN [record EXCEPT !.status = reply[v].kind, !.heard = TRUE]
                           ELSE [record EXCEPT !.heard = TRUE]
              /\ UNCHANGED <<page, away, active, commands, announced, reported, ready, guessed>>

\* `_read` returns the image or raises the failure, and frees the slot.
Read == /\ record.status \in {"image", "failure", "failed"}
        /\ record' = Idle
        /\ UNCHANGED <<page, away, active, commands, announced, reply, reported>>
        /\ UNCHANGED <<ready, unanswered, heard, guessed>>

Next == \/ \E v \in Views : \/ Open(v) \/ Show(v) \/ Freeze(v) \/ Resume(v) \/ Receive(v)
                            \/ Answer(v) \/ Announce(v) \/ Respond(v)
                            \/ \E sent \in BOOLEAN : Hide(v, sent) \/ Leave(v, sent)
                            \/ \E ok \in BOOLEAN : Finish(v, ok)
        \/ \E kind \in {"origin", "any"} : Start(kind)
        \/ Refuse \/ Expire \/ Read

\* Page lifecycle and agent calls without a view carry no fairness.
Spec == /\ Init /\ [][Next]_vars
        /\ \A v \in Views : WF_vars(Announce(v))   \* The socket delivers what a page sent.
        /\ \A v \in Views : WF_vars(Respond(v))
        /\ \A v \in Views : WF_vars(Receive(v))    \* A shown page runs its message handlers
        /\ \A v \in Views : WF_vars(Answer(v))
        /\ \A v \in Views : WF_vars(\E ok \in BOOLEAN : Finish(v, ok))  \* and the capture.
        /\ WF_vars(Expire)                         \* Deadlines pass, and the agent polls.
        /\ WF_vars(Read)
        /\ WF_vars(Start("origin"))                \* The agent keeps asking with the request.

-----------------------------------------------------------------------------

\* A view loses its preference only when it sent nothing since the kernel asked it something,
\* a capture or whether it is open.
\* Browser-reported failures and late replies show the view is live.
UnansweredIsSilent == \A v \in unanswered : v \in ready /\ ~heard[v]
\* A capture leaves the request's page, or picks one of several pages, only when the others
\* left the kernel's last question unanswered.
NoGuess == ~guessed
\* Once some page stays shown, the agent that keeps asking with the request keeps getting
\* images, whatever pages left or crashed before.
Recovers == <>[](\E v \in Views : page[v] = "shown") => []<>(record.status = "image")
\* A page that left without withdrawing stops making the name it shared ambiguous, when the
\* agent also asks by that name between captures.
Settles == SF_vars(Refuse) => \A v \in Views :
    <>[](page[v] = "shown" /\ \A w \in Views \ {v} : page[w] = "gone")
        => <>[](Choose("any") # "ambiguous")
=============================================================================
