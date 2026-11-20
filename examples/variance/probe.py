"""Probe: Python's statistics.pvariance on each case's list."""
import json
import statistics
import sys

for line in sys.stdin:
    case = json.loads(line)
    try:
        answer = {"id": case["id"], "output": {"variance": statistics.pvariance([float(x) for x in case["input"]["xs"]])}}
    except Exception as e:  # the code under test failed on this input
        answer = {"id": case["id"], "error": f"{type(e).__name__}: {e}"}
    print(json.dumps(answer))
