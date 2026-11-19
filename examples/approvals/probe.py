"""Probe: replays each case's steps on a fresh store and reports every step.

A stateful probe must start every case from a fresh state, so that a case
means the same thing whichever cases ran before it.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store  # noqa: E402

Store = {"set": store.ApprovalStore, "counting": store.CountingApprovalStore}[sys.argv[1]]

for line in sys.stdin:
    case = json.loads(line)
    s = Store()
    out = []
    for step in case["input"]["steps"]:
        if step["op"] == "call":
            out.append({"runs": s.allows(step["tool"])})
        else:
            getattr(s, step["op"])(step["tool"])
            out.append({})
    print(json.dumps({"id": case["id"], "output": {"steps": out}}))
