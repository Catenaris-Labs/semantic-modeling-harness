"""The gate written in Python, in a different style from the semantic model."""
import json
import sys


class Gate:
    def __init__(self, guards):
        self.guards = guards

    def resolve(self, decision, approval, has_agent):
        if decision != "ask":
            return decision
        if approval is None or not has_agent:
            return "deny"
        return "allow" if approval == "granted" else "deny"

    def execute(self, decision, approval, has_agent):
        if self.resolve(decision, approval, has_agent) != "allow":
            return False
        for denies in self.guards:
            if denies:
                return False
        return True


for line in sys.stdin:
    case = json.loads(line)
    i = case["input"]
    ran = Gate(i["guards"]).execute(i["decision"], i["approval"], i["hasAgent"])
    print(json.dumps({"id": case["id"], "output": {"runs": ran}}))
