"""Reference semantic model of a small permission gate, as a subject.

Rules:
  - "deny" never runs.
  - "ask" runs only when an approval channel exists, the call has an agent,
    and the answer is "granted".
  - any guard that says no (true) stops the call, even after approval.

In a real project this file is replaced by the Lean semantic model exported as a
command that speaks the same protocol.
"""
import json
import sys


def runs(case):
    decision = case["decision"]
    if decision == "ask":
        granted = case["approval"] == "granted" and case["hasAgent"]
        decision = "allow" if granted else "deny"
    return decision == "allow" and not any(case["guards"])


for line in sys.stdin:
    case = json.loads(line)
    print(json.dumps({"id": case["id"], "output": {"runs": runs(case["input"])}}))
