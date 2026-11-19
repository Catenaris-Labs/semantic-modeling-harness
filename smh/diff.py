"""Compare what the semantic model predicts with what the code does."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List


def view(answer: Dict[str, Any], observe: List[str]) -> Any:
    """The part of an answer that counts for comparison.

    A field the subject did not write is left out, so it never looks the same
    as a field written as null.
    """
    if "error" in answer:
        return {"error": True}
    out = answer["output"]
    return {name: out[name] for name in observe if name in out}


def same(a: Any, b: Any) -> bool:
    """JSON equality without Python's conveniences.

    Python treats True == 1 and False == 0, but in JSON `true` and `1` are
    different values, and an implementation that answers 1 where the semantic
    model answers true does not agree with it. Numbers still compare by value, so
    1 and 1.0 are the same (JavaScript cannot tell them apart).
    """
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def diff(cases: Iterable[Dict[str, Any]], semantics: Dict[int, Dict[str, Any]],
         impl: Dict[int, Dict[str, Any]], observe: List[str]) -> List[Dict[str, Any]]:
    """Every case where the two sides disagree on an observed field."""
    mismatches = []
    for case in cases:
        i = case["id"]
        expected, actual = view(semantics[i], observe), view(impl[i], observe)
        if not same(expected, actual):
            mismatches.append({
                "id": i,
                "input": case["input"],
                "semantics": expected,
                "implementation": actual,
                **({"implementationError": impl[i]["error"]} if "error" in impl[i] else {}),
                **({"semanticsError": semantics[i]["error"]} if "error" in semantics[i] else {}),
            })
    return mismatches
