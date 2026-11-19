"""Semantic model of a dispatcher, for the fields that have exactly one answer.

Rules:
  - agent k is free when it is not busy and is not the reserved agent.
  - the call is queued exactly when no agent is free.

Which free agent gets the call is left open, so this file does not compute
"agent"; judge.py checks it instead.
"""
import json
import sys


def free_agents(case):
    return [k for k, busy in enumerate(case["busy"]) if not busy and k != case["reserved"]]


for line in sys.stdin:
    case = json.loads(line)
    print(json.dumps({"id": case["id"], "output": {"queued": not free_agents(case["input"])}}))
