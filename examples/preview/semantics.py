"""Semantic model of a text preview.

preview(text, limit): text itself when it has at most `limit` characters,
otherwise its first `limit` characters followed by "…".

"Character" means a Unicode code point, so an emoji counts as one.
"""
import json
import sys


def preview(text, limit):
    return text if len(text) <= limit else text[:limit] + "…"


for line in sys.stdin:
    case = json.loads(line)
    i = case["input"]
    print(json.dumps({"id": case["id"], "output": {"preview": preview(i["text"], i["limit"])}}))
