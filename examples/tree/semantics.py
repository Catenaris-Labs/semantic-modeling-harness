"""Semantic model of a binary tree summary.

A tree is "leaf" or {"node": {"value": v, "left": t, "right": t}}.
  - size: the number of nodes (a leaf has none);
  - height: 0 for a leaf, 1 + the larger height of the two subtrees for a node;
  - inorder: the values of the left subtree, then the node's, then the right's.
"""
import json
import sys


def summary(t):
    if t == "leaf":
        return 0, 0, []
    n = t["node"]
    ls, lh, li = summary(n["left"])
    rs, rh, ri = summary(n["right"])
    return ls + 1 + rs, 1 + max(lh, rh), li + [n["value"]] + ri


for line in sys.stdin:
    case = json.loads(line)
    size, height, inorder = summary(case["input"]["tree"])
    print(json.dumps({"id": case["id"], "output": {"size": size, "height": height, "inorder": inorder}}))
