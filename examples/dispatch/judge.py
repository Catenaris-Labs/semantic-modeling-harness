"""Judge for the dispatcher: accepts any answer the rules allow.

Rules for "agent":
  - when some agent is free, it must be the index of one of them;
  - when none is free, it must be null.

In a Lean project this is `decide (Spec input output)` exported as a command.
"""
import json
import sys


def free_agents(case):
    return [k for k, busy in enumerate(case["busy"]) if not busy and k != case["reserved"]]


def judge(msg):
    """None to accept, or the reason for rejecting."""
    if "error" in msg:
        return f"the dispatcher failed: {msg['error']}"
    case, output = msg["input"], msg["output"]
    if "agent" not in output:
        return 'the answer has no "agent" field'
    agent, free = output["agent"], free_agents(case)
    if not free:
        return None if agent is None else f"no agent is free, so agent must be null, got {agent!r}"
    # bool is a subclass of int in Python; true is not an agent index.
    if not isinstance(agent, int) or isinstance(agent, bool) or agent not in free:
        return f"agent {json.dumps(agent)} is not free (free agents: {free})"
    return None


for line in sys.stdin:
    msg = json.loads(line)
    reason = judge(msg)
    verdict = {"id": msg["id"], "verdict": "accept" if reason is None else "reject"}
    if reason is not None:
        verdict["reason"] = reason
    print(json.dumps(verdict))
