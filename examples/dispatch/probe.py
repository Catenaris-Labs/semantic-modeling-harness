"""Probe: reads cases on stdin, calls the dispatcher, writes what it did."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dispatcher  # noqa: E402

pick = {"lowest": dispatcher.pick_lowest, "highest": dispatcher.pick_highest,
        "buggy": dispatcher.pick_buggy}[sys.argv[1]]

for line in sys.stdin:
    case = json.loads(line)
    i = case["input"]
    agent = pick(i["busy"], i["reserved"])
    print(json.dumps({"id": case["id"], "output": {"agent": agent, "queued": agent is None}}))
