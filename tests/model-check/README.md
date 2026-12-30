# Model checks

The specifications in this package model Lens code where two callers, threads,
or messages can interleave. [`tla`](https://www.npmjs.com/package/tla), a
TypeScript checker for [TLA+](https://lamport.azurewebsites.net/tla/tla.html),
explores every reachable state within each model's bounds. `vp run test` runs
the package, and the Python tests replay Capture witnesses through a Lens.

```sh
vp run @marimo-lens/model-check#test                      # every model
(cd tests/model-check && pnpm exec vp test run kernel/reconnect.test.ts)  # one model
uv run pytest -q packages/marimo-lens/tests/test_capture_model.py      # Capture replay
```

Each model is a `.tla` spec, a `.cfg` with its bounds, guards, and properties,
and a `.test.ts` suite. Each action's comment names the function it models.
The suites check the models through `check-model.ts`:

- `expectComplete(model, { disabled })` explores every reachable state, passes
  every configured invariant and property, and takes every action at least
  once. It counts the actions in a second check beside the temporal properties. `disabled` names the actions this configuration keeps off. A listed
  action that runs fails the check, as does an unlisted action that never runs.
- `expectReachable(model, scenario)` finds a trace to a state that satisfies
  `scenario`.
- `expectViolation(model, guard, invariant, ordered)` sets `guard` to `FALSE`
  and expects `invariant` to fail on a trace that takes the `ordered` actions
  in that order.
- `expectLivenessViolation(model, guard, property)` sets `guard` to `FALSE`
  and expects the temporal `property` to fail.
- `expectFairnessRequired(model, action, property)` drops `WF_vars(action)`
  from `Spec` and expects `property` to fail.

A guard is a `TRUE` constant in the `.cfg` that switches on one fix in the
code. Each guard has a violation test, so every fix the model checks is
needed. Two complete checks list disabled actions: the Outbox worker
configuration keeps off `CheckDue` and `Busy`, which the synchronous caller
runs, and NoteCommit keeps off `Deadline` and `HandleCreate`, which only
`WaitForReply = FALSE` and `NoteWithSelection = FALSE` reach.

| Model                                       | Properties                                                                                                                                                                                                                                                                                                                                        | Bounds                                                                                                                                                                                      | Code and regression tests                                                                                                                                                                                                                                                                                                                                  |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Outbox](kernel/Outbox.tla)                 | A reopening keeps its queued request. A due commit has a flusher. Each open commit eventually sends or shows a failure if callbacks return.                                                                                                                                                                                                       | One request with two openings, two callers, one chosen agent, with and without a worker.                                                                                                    | `_core/services/outbox.py`. `test_outbox.py` exercises overlapping sends, reopens, and callbacks through `Outbox`.                                                                                                                                                                                                                                         |
| [Follow](kernel/Follow.tla)                 | Only the current notebook stream changes the followed document.                                                                                                                                                                                                                                                                                   | Two successive owners, two streams, one late loss callback.                                                                                                                                 | `LensRuntime.follow` and `unfollow`. `test_runtime_lock.py` holds `stop` open while the old stream reports a loss.                                                                                                                                                                                                                                         |
| [Opening](kernel/Opening.tla)               | Each delivery line names the opening its message carried. A reply keyed by an ended opening resolves nothing. The record names the resolver as it reported itself. A standing answer reads only the reply shown.                                                                                                                                  | One request with two openings, two agents with the same name, one other resolver and one delayed answer.                                                                                    | `Outbox._flush`, `LensRuntime.deliver`, `LensSession.resolve` and `Recording.set_standing`. `test_history.py` delays an answer. `test_outbox.py` replies to an earlier opening, and `test_evaluation.py` sends two requests to same-name agents.                                                                                                           |
| [Continuity](kernel/Continuity.tla)         | No open request claims a change the stream did not show live. Edit lines keep host order across a loss.                                                                                                                                                                                                                                           | One open request, one loss and resume, catch-up reads, two changes during the loss, the file's and an agent's live changes.                                                                 | `LensRuntime._document`, `_gap`, and `catch_up`, and `Continuity`. `test_attribution.py` edits across a dropped stream.                                                                                                                                                                                                                                    |
| [Reconnect](kernel/Reconnect.tla)           | Each edit line moves the host's document forward and starts where the previous one ended. Once the live stream delivered its queue, Lens holds the host's document.                                                                                                                                                                               | One loss and resume, one host restart that starts versions over under a new notebook ID, three host changes per lifetime, one catch-up read at a time, and one failed read during the loss. | `Replica.take`, `Follower._run`, `LensRuntime._document` and `catch_up`, and `Continuity.observe` and `lost`. `test_runtime_lock.py` delivers a Reset older than a read made during the loss, with and without a failed read between, and a restarted notebook's Reset after such a read. `test_follower.py` restarts versions only for a 404 or `NoHost`. |
| [JournalRead](kernel/JournalRead.tla)       | A read of a stable record path returns that file's lines.                                                                                                                                                                                                                                                                                         | One reader, one writer swapping two files with equal size and modification time and rewriting each in place.                                                                                | `FileJournal._follow` and `follow`. `test_journal.py` replaces, shortens, and rewrites the file between reads.                                                                                                                                                                                                                                             |
| [Capture](kernel/Capture.tla)               | A capture returns the rendering of the view it chose. Only that view rasterizes the output.                                                                                                                                                                                                                                                       | Two views that render the same cell, two captures, replies in any order, views that close mid-capture.                                                                                      | `OutputCaptureSlot.image`, `accept_response`, and `view_released`, and `OutputCaptureTransport.accept`. `test_output_capture.py` replies from the other view, to an earlier capture, and after the view closed. `test_capture_model.py` replays witnesses through a Lens.                                                                                  |
| [ViewChoice](kernel/ViewChoice.tla)         | A view loses its preference only when it sent nothing since the kernel last asked it for a capture or whether it is open. A capture leaves the request's page only when that page left the last question unanswered. An agent that keeps asking recovers once a page stays, and a page that left in silence stops making a shared name ambiguous. | Two page loads under the same view and source keys, the request made in one. One page hides, freezes, or leaves and returns at most once. One reported failure.                             | `OutputCaptureSlot._choose`, `_ask`, `_expire`, `view_ready`, and `accept_response`, and the page lifecycle and `accept` in `OutputCaptureTransport`. `test_output_capture.py` reloads, closes, and restores pages in silence, and answers the kernel's question and a capture after its deadline.                                                         |
| [NoteCommit](widget/NoteCommit.tla)         | Done eventually saves or reports an error, also after a lost reply. A save requires the kernel to accept the commit, and an error means the kernel will not save the note later. A drawing never becomes a request without its note.                                                                                                              | One click, on a request or on a drawing, two unrelated writes, one lost reply. Traits, replies, and a busy kernel's handling arrive separately.                                             | `saveNote`, `useRevisionedMutations`, `answerTo`, and `LensProtocolClient`. `packages/widget/src/app/note-commit.test.ts` drives a mounted widget through each interleaving, and `drawing.test.ts` holds the kernel's answer to a new selection.                                                                                                           |
| [NoteConflict](widget/NoteConflict.tla)     | What the analyst typed stays in the open editor until a save closes it, also when the request closes. A commit replaces only the note and opening the editor showed at Done. Done eventually saves or reports an error.                                                                                                                           | One editor, two clicks. Another view's note, an agent's resolve, one reopen, and one unrelated write.                                                                                       | `writtenDraft`, `draftConflict`, `saveNote`, `useRevisionedMutations`, and `LensSession.put_selection`. `packages/widget/src/app/note-commit.test.ts` shows another view's note beside the draft and stops a retry after a reopen.                                                                                                                         |
| [AttentionQueue](widget/AttentionQueue.tla) | A ready head has a scheduled effect. Each ready event reaches the controller or its matching stop cancels it. A Trail stays visible until it ends, then any live work resumes.                                                                                                                                                                    | Two queued messages, one observed arrival, resolvable targets, revisions 0 and 1.                                                                                                           | `useTargetAttention` and `TargetAttentionController`. `attention-queue.test.ts` replays message order and cancellation. `target-attention.test.ts` covers held and timed Trails.                                                                                                                                                                           |

Weak fairness requires a continuously enabled step to eventually run. Each
`WF_vars` conjunct in a `Spec` names the scheduling the code relies on:

- React runs scheduled effects in a mounted view.
- JavaScript runs the promise continuations and timers of a note save, the
  kernel handles its put once it is free, and the host delivers the reply or
  drops it with the connection, and delivers the state.
- The Outbox caller checks the deadline or the worker wakes, and a running
  flush advances as the host send returns or raises.
- A view's socket delivers what the page sent, a shown page answers the kernel
  and finishes its capture, the capture deadline passes, and the agent polls and
  keeps asking with the request.

Callback return, host changes, incoming messages, page lifecycle, and analyst
actions carry no fairness assumption. The Outbox, NoteCommit, and
AttentionQueue suites use `expectFairnessRequired` to show that their
properties need each conjunct.

The widget replays also generate event sequences with
[fast-check](https://fast-check.dev/docs/advanced/model-based-testing/). Set
`LENS_MODEL_DEEP=1` to run 250 sequences per property.

## Capture replay

`test_capture_model.py` asks tla-ts for the shortest trace to each scenario in
its `SCENARIOS`, then performs every action of that trace on a `BrowserLens`
through the messages a browser view sends. Each poll of `cell_image` must
return what the model's state predicts. Two negative controls patch
`OutputCaptureSlot`, one to keep a capture when its view closes and one to
repeat request IDs, and expect the replay to diverge at the predicted step.

The witnesses are computed on each run, so the root `pytest` task caches on
the kernel models, `tests/model-check/package.json`, and `pnpm-lock.yaml`. A
search that fails or runs past 60 seconds fails the replays with the
checker's stderr.

## Reading a counterexample

A failed check prints the search status, the broken property, the numbered
actions of the trace, and every variable in its last state, above the diff of
expected and actual outcomes. With `GuardUnanswered = FALSE`, ViewChoice
fails like this, shortened here:

```text
liveness-violation after 83207 distinct states, depth 34
violates Recovers
trace: 1 Init, 2 Open, 3 Announce, ..., 9 Leave, 10 Start, 11 Expire, 12 Read, then Start("origin") returns to step 10
state 12: page = [a |-> "gone", b |-> "shown"], ready = {"a", "b"}, unanswered = {}, ...
```

Page `a` left without withdrawing, so each `Start` chooses it again and each
capture expires. A liveness trace ends with `then X returns to step n` for
such a cycle, or `then stays at step n` when the behavior stops. Read each
action's comment in the spec for the function it models, and compare the last
state with the property it breaks. A complete check that fails on coverage
names each action that never runs or that runs while listed in `disabled`.

## Changing modeled code

1. Find the actions whose comments name the changed function, and compare
   their guards, lock boundaries, callbacks, and awaits with the code.
2. Update the action, then run the package. A new counterexample is a
   candidate until a test reproduces it through the public API, with a
   scripted messenger, stream, threading event, or fake clock controlling the
   interleaving.
3. Keep a reproduced trace as a regression test beside the code, fix the
   code, and check the fix with its guard disabled.
4. When the trace cannot happen, correct the action that allowed it and run
   the package again.
5. When a Capture action changes, run `test_capture_model.py` and extend its
   replay for any new action.
