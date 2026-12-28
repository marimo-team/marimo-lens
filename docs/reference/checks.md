---
title: Checks
description: The rules that lens.check() and marimo-lens check apply to open selections, custom targets and the request record.
---

# Checks

`lens.check()` compares open selections, custom targets and the request record
with the notebook as it is now. An empty list means that nothing needs attention.

```python
import marimo_lens

lens = marimo_lens.connect()
for diagnostic in lens.check():
    print(diagnostic["code"], diagnostic["message"])
```

```text
LV003 S1 was selected before cell `Hbol` (revenue_chart) changed, so its note and image describe the earlier output.
```

Each result has a `code`, `name`, `severity` and `message`, and the `cellId` and
`requestId` it concerns, or `None`. Warnings come first.

To check the record of a notebook file, for example in CI, run
[`marimo-lens check`](./cli#check).

## Selections

| Code    | Name                     | Severity | Meaning                                                 |
| ------- | ------------------------ | -------- | ------------------------------------------------------- |
| `LV001` | `stale-output`           | warning  | The selected output comes from a stale cell.            |
| `LV002` | `failed-output`          | warning  | The cell behind the selected output failed.             |
| `LV003` | `changed-since-selected` | info     | The code behind the output changed after the selection. |
| `LV004` | `mark-not-shown`         | warning  | An agent's mark cannot show on its output.              |

## Custom targets

| Code    | Name                  | Severity | Meaning                                                |
| ------- | --------------------- | -------- | ------------------------------------------------------ |
| `LT001` | `missing-source-cell` | warning  | A target names a cell that the notebook does not have. |
| `LT002` | `undefined-source`    | warning  | A target names a value that its cell does not define.  |

## Request record

| Code    | Name                     | Severity | Meaning                                                                              |
| ------- | ------------------------ | -------- | ------------------------------------------------------------------------------------ |
| `LR001` | `unreadable-record-line` | warning  | The [record](./record) has lines that Lens cannot read.                              |
| `LR002` | `missing-code`           | info     | The record has no code for a change, so its status is unknown.                       |
| `LR003` | `lost-cell`              | info     | A cell from an earlier request is gone.                                              |
| `LR004` | `missing-image`          | info     | The image of an earlier selection is gone.                                           |
| `LR005` | `unreadable-record`      | warning  | Lens could not read the record at all.                                               |
| `LR006` | `partial-record`         | info     | The record is larger than 16 MiB, so the oldest lines were skipped.                  |
| `LR007` | `lost-change`            | info     | An earlier change was removed or rewritten.                                          |
| `LR008` | `unasked-reversal`       | warning  | An edit undid a change that the [rule](../agents#respect-earlier-requests) protects. |
| `LR009` | `conflicting-standing`   | warning  | Two answers disagree on whether a request is still wanted.                           |
| `LR010` | `edited-change`          | warning  | An edit touched a protected change. Read both versions to judge it.                  |
