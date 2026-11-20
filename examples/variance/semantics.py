"""Semantic model of the population variance of a list of doubles.

Rules:
  - the variance of xs is the mean of (x - mean)^2, computed exactly on the
    values the doubles stand for, then rounded to the nearest double;
  - an empty list has no variance: that is an error.

Computing exactly (with fractions) is what makes this a specification rather
than another floating-point algorithm; implementations are compared with a
relative tolerance (see domain.json).
"""
import json
import sys
from fractions import Fraction

for line in sys.stdin:
    case = json.loads(line)
    xs = [Fraction(x) for x in case["input"]["xs"]]
    if not xs:
        print(json.dumps({"id": case["id"], "error": "variance of an empty list"}))
        continue
    mean = sum(xs) / len(xs)
    variance = sum((x - mean) ** 2 for x in xs) / len(xs)
    print(json.dumps({"id": case["id"], "output": {"variance": float(variance)}}))
