"""Probe: replays each case's steps on a fresh ring buffer of capacity 3."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ring  # noqa: E402

Buffer = {"ring": ring.RingBuffer, "buggy": ring.BuggyRingBuffer}[sys.argv[1]]

for line in sys.stdin:
    case = json.loads(line)
    buf = Buffer(3)
    out = []
    try:
        for step in case["input"]["steps"]:
            op, args = (step, {}) if isinstance(step, str) else next(iter(step.items()))
            if op == "push":
                buf.push(args["x"])
                out.append({})
            else:
                out.append({"value": buf.pop()})
        answer = {"id": case["id"], "output": {"steps": out}}
    except Exception as e:  # the code refused an operation
        answer = {"id": case["id"], "error": f"{type(e).__name__}: {e}"}
    print(json.dumps(answer))
