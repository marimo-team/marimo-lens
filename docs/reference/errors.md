---
title: Errors and limits
description: Lens error codes, recovery actions, argument rules, and resource limits.
---

# Errors and limits

A [`LensError`](../api#lenserror) carries a `code`. Find it here with its fix. An
argument of the wrong type or value raises `TypeError` or `ValueError`.

## Error codes

| Code                      | What to do                                                                                   |
| ------------------------- | -------------------------------------------------------------------------------------------- |
| `lens_unavailable`        | Run the cell that imports marimo or [mount Lens](../api#mount).                              |
| `lens_cell_exists`        | Keep a single agent-managed mount cell.                                                      |
| `settings_invalid`        | Fix the named [setting](../api#settings) and mount again.                                    |
| `lens_closed`             | Reconnect with `connect()`.                                                                  |
| `revision_conflict`       | Reread the brief and check the latest selection.                                             |
| `selection_not_found`     | Check `lens.requests` for open selections.                                                   |
| `mark_not_found`          | Check `lens.marks` for current marks.                                                        |
| `request_not_found`       | Use a current opening or an unambiguous recorded request ID.                                 |
| `request_limit_reached`   | Resolve an open chat request first.                                                          |
| `mark_is_request`         | Resolve the selection request instead of removing its mark.                                  |
| `comment_limit_reached`   | Put further details in the summary.                                                          |
| `mark_exists`             | Comment on the existing mark.                                                                |
| `mark_unavailable`        | Check the browser's placement error before revealing the mark.                               |
| `mark_limit_reached`      | Remove read agent marks or resolve answered requests.                                        |
| `mark_context_limit`      | Shorten agent text to leave room for analyst selections.                                     |
| `mark_not_request`        | Reveal the agent mark to show it.                                                            |
| `selection_read_only`     | Replace an agent mark with `unmark()` and `mark()`.                                          |
| `selection_context_limit` | Shorten notes or remove unused selections.                                                   |
| `unasked_reversal`        | Restore the earlier change or [ask before reversing it](../agents#respect-earlier-requests). |
| `undoes_mismatch`         | Name only earlier requests whose changes you reversed.                                       |
| `record_full`             | Save the notebook or make the record folder writable.                                        |
| `runtime_unavailable`     | Retry when marimo can read the cells.                                                        |
| `cell_not_found`          | Pass a current cell ID or the request object.                                                |
| `browser_unavailable`     | Display Lens in an active browser.                                                           |
| `capture_pending`         | Repeat `cell_image()` in the next kernel call.                                               |
| `capture_busy`            | Finish the pending capture first.                                                            |
| `view_ambiguous`          | Pass the request or a unique view name as `view=`.                                           |
| `view_unavailable`        | Reopen the requested view or select a listed view.                                           |
| `capture_timeout`         | Retry with the same `view=`. Lens now prefers views that answered.                           |
| `output_unavailable`      | Run the cell and wait for the output.                                                        |
| `capture_failed`          | Check browser errors and verify with code and data.                                          |

## Browser errors

The browser reports these when Lens refuses a change. Nothing is lost.

| Code                         | Cause                                                              |
| ---------------------------- | ------------------------------------------------------------------ |
| `agents_unavailable`         | This Lens cannot send requests to agents.                          |
| `selection_limit_reached`    | 64 marks are already open.                                         |
| `invalid_image`              | The image arrived with invalid metadata.                           |
| `invalid_png`                | The image is not a complete PNG.                                   |
| `image_metadata_mismatch`    | The width, height or SHA-256 does not match the PNG.               |
| `image_too_large`            | The image is over 8 MiB.                                           |
| `image_dimensions_exceeded`  | The image is over 2,048 pixels per edge or 4 megapixels.           |
| `image_store_full`           | The images of open selections would pass 64 MiB.                   |
| `image_not_found`            | No open selection or recorded request has this image.              |
| `selection_identity_changed` | An update changed the label, target, description or creation time. |
| `selection_capture_changed`  | An update moved a mark and kept its old image.                     |
| `selection_label_conflict`   | An open selection already has the label of the reopened one.       |
| `selection_already_open`     | The selection to reopen is already open.                           |
| `resolution_not_found`       | The record has no selection to reopen.                             |

## Limits

| Resource                              | Limit                                                                                          |
| ------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Open marks (analyst + agents)         | 64 total, at most 32 by agents                                                                 |
| Comments per mark                     | 32, each at most 4,000 UTF-16 code units                                                       |
| Author name                           | 64 UTF-16 code units                                                                           |
| Selection note                        | 4,000 UTF-16 code units                                                                        |
| Cell ID or selection ID               | 128 UTF-16 code units                                                                          |
| Configured or exact DOM selector      | 1,024 UTF-16 code units                                                                        |
| Producing cell IDs per DOM target     | 64                                                                                             |
| Reveal label                          | 40 UTF-16 code units                                                                           |
| Resolution summary                    | 240 UTF-16 code units                                                                          |
| Reveal message                        | 1,000 UTF-16 code units                                                                        |
| Timed reveal                          | 1 to 300,000 milliseconds                                                                      |
| Open chat requests                    | 16, naming at most 16 cells each                                                               |
| Unread receipts shown                 | Newest 16                                                                                      |
| Requests in the sheet                 | Up to 100 read and 100 interrupted requests within 96,000 bytes                                |
| In-memory record                      | 1,024 lines within 64 MiB (oldest evicted first)                                               |
| Unwritten record lines                | 256 lines within 64 MiB (then `resolve()` raises `record_full`)                                |
| Open-mark state                       | 56,000 UTF-8 bytes of compact JSON total, agent writes leaving 16,000 for the analyst          |
| Message to an agent                   | 8 requests and 32,768 UTF-8 bytes of JSON (notes cut to 1,000 UTF-16 code units, 8 cells each) |
| Standalone text                       | 64,000 characters                                                                              |
| Brief                                 | 4,000 characters (1,000-character note, at most 8 earlier and 8 other requests)                |
| Request history rows                  | Newest 256 requests, at most 8 added and 8 removed statements per change                       |
| Retained cell source                  | 24,000 characters shared across relevant cells                                                 |
| Cells in a notebook snapshot          | 1,000 (requested cells and upstream cells first)                                               |
| Cells in standalone text              | 64                                                                                             |
| Reported omitted cell IDs             | 16 plus exact omitted count                                                                    |
| Controls in standalone text           | 16                                                                                             |
| One PNG                               | 8 MiB, 2,048 pixels per edge, 4 megapixels                                                     |
| Stored selection-image bytes per Lens | 64 MiB                                                                                         |
| Changed cells per record line         | 64                                                                                             |
| Code text in the record               | 262,144 characters per text (longer texts omitted), 4 MiB per line                             |
| Record read                           | Last 16 MiB of each record file                                                                |

UTF-16 code units match the browser protocol (most characters use 1, characters
outside the Basic Multilingual Plane use 2).
