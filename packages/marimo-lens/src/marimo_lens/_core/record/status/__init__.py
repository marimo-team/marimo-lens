"""Report whether each recorded change is still present in the current notebook.

A status is a fact about the code. It says nothing about whether anyone
still wants the change, which only a person's standing says, nor whether an
edited statement still means the same, which a reader judges.

A change is judged inside its own cell. It is present while every statement
it added stands in the cell as written and what it removed stays gone.
Statements compare by a normal form that absorbs only edits that cannot
change what code does, listed in `_core/notebook/normal.py`.

A change is gone when the code shows so. It was removed when the cell holds
its earlier code again, the cell was deleted, or an added statement is gone
with no name of it still bound. It was rewritten when other code took that
place: its code moved to other cells, or the statement in its place holds
nothing the change inserted, inverts a comparison it inserted, puts it under
a `not` or `~` or beside an `or` or `|`, or replaces its arithmetic
operator.

Any other edit leaves the status unknown. The recorded statement is
`edited` and carries the code now, and `reason` gives both. So does a
statement the change removed that stands again beside what it added, and an
added statement that now runs on the other side of one it shares a name with.

A change that only moved statements is present while that order stands and
removed when the earlier one is back, and one that only changed comments
follows their text the same way. A prose cell, one string or `mo.md()`
call, is judged by sentence: one that stands is present, one that shares at
least `SENTENCE_MATCH` of its words with a sentence the cell gained was
edited, and any other is gone. A change that only reformatted code has
nothing to lose and stays present.

The cell is followed from the request to the notebook now, through recorded
requests in the order they resolved. Across kernels a recorded cell continues
in the one change of a later kernel that starts from the code a line left, or,
since saving and reopening a notebook can reformat code, from the same
statements when no other cell of that kernel's baseline held them.
`CurrentCells` then finds the cell that continues it in the notebook now.

Edit lines are steps like any other, so a change that an unrequested edit
removed, rewrote, or edited names that edit in `changedBy`. A gap between two lines that no line
recorded, such as an edit in a session Lens could not follow, is
`unrecorded`. A lost statement that no other cell holds, and whose names no
other cell newly defines, may have moved into a helper. It moved to the cells
the line that changed it changed to hold every word the statement inserted or
to make a call the cell stopped making.

A status is also unknown when the record left out code it needs, when the
snapshot cannot show where the cell is now, or when the cell parsed after the
change and does not parse now. `reason` says which.

A present change has an effect. It is unknown when the change's statements
may modify in place an object the cell reads from another cell, which marimo's
graph does not follow. `_core/notebook/mutations.py` holds the rule: a store
to the object, or a call on it or with it whose result the cell drops.
It is shadowed when every statement it added assigns names that a later
statement assigns again before anything reads them. Otherwise, for a request
that pointed at cells, it reaches them when its cell is one of them, feeds
them, or reads them, and is detached when its cell does none of that.
"""
