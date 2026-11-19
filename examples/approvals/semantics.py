"""Semantic model of an approval store, checked over sequences of operations.

State: the set of tools the user has approved.
  - grant(t)  adds t.
  - revoke(t) removes t, however many times it was granted.
  - call(t)   runs exactly when t is approved.

Each case is a whole sequence, run from an empty store. The output has one
entry per step: {"runs": ...} for a call, {} otherwise.
"""
import json
import sys


def replay(steps):
    approved = set()
    out = []
    for step in steps:
        op, tool = step["op"], step["tool"]
        if op == "grant":
            approved.add(tool)
            out.append({})
        elif op == "revoke":
            approved.discard(tool)
            out.append({})
        else:
            out.append({"runs": tool in approved})
    return out


for line in sys.stdin:
    case = json.loads(line)
    print(json.dumps({"id": case["id"], "output": {"steps": replay(case["input"]["steps"])}}))
