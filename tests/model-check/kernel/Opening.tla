------------------------------ MODULE Opening ------------------------------
EXTENDS Naturals
CONSTANTS GuardCarried, GuardKey, GuardReported, GuardAnswer
VARIABLES current, chosen, flight, inbox, deliveries, last, resolutions, reopened, shown, read
vars == <<current, chosen, flight, inbox, deliveries, last, resolutions, reopened, shown, read>>

\* Two agents attach with the same name, so a name never tells them apart.
Agents == {"a", "b"}

\* _core/services/session.py `LensSession.put_selection`. The analyst commits opening 1 of one request.
\* `current` is the open opening, or 0 once the request resolved.
Init == /\ current = 1 /\ chosen \in Agents /\ flight = <<>> /\ inbox = {}
        /\ deliveries = {} /\ last = "none" /\ resolutions = {} /\ reopened = FALSE
        /\ shown = 0 /\ read = 0

\* _core/services/outbox.py `Outbox.choose`. The analyst picks the recipient in the sheet.
Choose == /\ \E agent \in Agents : chosen' = agent
          /\ UNCHANGED <<current, flight, inbox, deliveries, last, resolutions, reopened, shown, read>>

\* _core/services/outbox.py `Outbox._flush`. The send carries the opening the snapshot held.
Send == /\ flight = <<>> /\ current # 0
        /\ ~\E line \in deliveries : line[1] = current
        /\ flight' = <<chosen, current>>
        /\ UNCHANGED <<current, chosen, inbox, deliveries, last, resolutions, reopened, shown, read>>

\* _core/services/outbox.py `Outbox._flush` calls `Delivered`, and _core/services/runtime.py
\* `LensRuntime.deliver` writes the delivery line. The request may have reopened meanwhile.
Finish == /\ flight # <<>>
          /\ inbox' = inbox \cup {flight}
          /\ deliveries' = deliveries \cup
                 {<<IF GuardCarried \/ current = 0 THEN flight[2] ELSE current, flight[1]>>}
          /\ last' = flight[1] /\ flight' = <<>>
          /\ UNCHANGED <<current, chosen, resolutions, reopened, shown, read>>

\* The resolver the record keeps. With the guard, the name the caller passed. Without it, the
\* agent the request last went to when the names match, as every agent's name here does.
Recorded(agent) == IF GuardReported \/ last = "none" \/ agent = "other" THEN "reported" ELSE last

Resolution(agent, key) ==
    /\ resolutions' = resolutions \cup
           {[opening |-> current, key |-> key, actor |-> agent, recorded |-> Recorded(agent)]}
    /\ current' = 0
    /\ UNCHANGED <<chosen, flight, inbox, deliveries, last, reopened, shown, read>>

\* _core/services/session.py `LensSession.resolve` through _core/request.py `Requests`. The agent
\* indexes `lens.requests` by the opening its message named, as the message's `resolve` call does.
ReplyByOpening == \E message \in inbox :
                      /\ current # 0 /\ (GuardKey => message[2] = current)
                      /\ Resolution(message[1], message[2])

\* An agent that read `lens.requests` again resolves the request by its label.
ReplyByLabel == \E message \in inbox : current # 0 /\ Resolution(message[1], 0)

\* Someone other than the agents resolves it, such as the analyst from a chat or another kernel caller.
ResolveElsewhere == current # 0 /\ Resolution("other", 0)

\* _core/services/session.py `LensSession.reopen_selection`. Reopening starts opening 2.
Reopen == /\ current = 0 /\ ~reopened /\ current' = 2 /\ reopened' = TRUE
          /\ UNCHANGED <<chosen, flight, inbox, deliveries, last, resolutions, shown, read>>

\* A standing answer can wait in one view while another reopens the request.
Latest == IF \E r \in resolutions : r.opening = 2 THEN 2 ELSE 1
Show == /\ current = 0 /\ shown = 0 /\ shown' = Latest
        /\ UNCHANGED <<current, chosen, flight, inbox, deliveries, last, resolutions, reopened, read>>

\* _core/services/recording.py Recording.set_standing writes one answer and its read together.
Answer == /\ shown # 0 /\ read = 0 /\ (GuardAnswer => shown = Latest)
          /\ read' = Latest
          /\ UNCHANGED <<current, chosen, flight, inbox, deliveries, last, resolutions, reopened, shown>>

AnswerReadsShown == read = 0 \/ read = shown

Next == Choose \/ Send \/ Finish \/ ReplyByOpening \/ ReplyByLabel \/ ResolveElsewhere \/ Reopen \/ Show \/ Answer
Spec == Init /\ [][Next]_vars

\* Each delivery line names the opening its message carried.
\* _core/services/runtime.py `LensRuntime.deliver` and development_docs/request-record.md
DeliveredOpening == \A line \in deliveries : <<line[2], line[1]>> \in inbox
\* A reply keyed by an opening that ended resolves nothing.
\* _core/request.py `Requests` and _core/services/outbox.py `envelope`
OpeningKey == \A resolution \in resolutions :
                  resolution.key # 0 => resolution.key = resolution.opening
\* The record never names an agent ID the resolver did not report as its own.
\* _core/services/session.py `LensSession.resolve`
ReportedResolver == \A resolution \in resolutions :
                        resolution.recorded \in {"reported", resolution.actor}
=============================================================================
