"""Semantic model of a bounded FIFO queue with capacity 3, and its precondition.

  semantics.py               compute mode: replay the steps on an empty queue.
  semantics.py precondition  which inputs are valid.

Rules:
  - push(x) is allowed only when the queue holds fewer than 3 items; it appends x.
  - pop is allowed only when the queue is not empty; it removes and returns the
    oldest item.

The output has one entry per step: {} for a push, {"value": x} for a pop.
Steps use the domain's "external" encoding, Lean's derived JSON format:
{"push": {"x": 3}} and "pop".
"""
import json
import sys

CAPACITY = 3


def op_of(step):
    """("push", {"x": 3}) for {"push": {"x": 3}}, ("pop", {}) for "pop"."""
    return (step, {}) if isinstance(step, str) else next(iter(step.items()))


def first_invalid_step(steps):
    """Index of the first step its precondition forbids, or None."""
    size = 0
    for i, step in enumerate(steps):
        if op_of(step)[0] == "push":
            if size == CAPACITY:
                return i, "push on a full queue"
            size += 1
        else:
            if size == 0:
                return i, "pop on an empty queue"
            size -= 1
    return None


def replay(steps):
    queue, out = [], []
    for step in steps:
        op, args = op_of(step)
        if op == "push":
            queue.append(args["x"])
            out.append({})
        else:
            out.append({"value": queue.pop(0)})
    return out


mode = sys.argv[1] if len(sys.argv) > 1 else "semantics"
for line in sys.stdin:
    case = json.loads(line)
    steps = case["input"]["steps"]
    if mode == "precondition":
        bad = first_invalid_step(steps)
        answer = {"id": case["id"], "valid": bad is None}
        if bad is not None:
            answer.update(step=bad[0], reason=bad[1])
    else:
        answer = {"id": case["id"], "output": {"steps": replay(steps)}}
    print(json.dumps(answer))
