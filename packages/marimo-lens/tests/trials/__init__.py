"""Trials give an agent a request on a live notebook and check what it leaves.

A trial copies `workspace/`, lets a colleague and then the analyst use its
notebook as a case in `cases.toml` describes, and hands the case's message to an
agent, which is a harness running a model, both from `agents.toml`. `cases.py`
holds what a case may say and how its result is checked, `trial.py` runs one,
`kernel.py` is the part that runs inside the notebook, and `agent.py` runs the
agent.
"""
