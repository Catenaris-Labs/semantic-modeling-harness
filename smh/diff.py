"""Compare what the semantic model predicts with what the code does."""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional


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
        # Python's json reads and writes NaN; two NaN answers agree.
        if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
            return True
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def first_difference(a: Any, b: Any, path: str = "") -> Optional[str]:
    """Where two JSON values first differ, as a path like `steps[2].runs`.

    None when they are the same. For a sequence of steps this names the first
    step that went wrong.
    """
    if same(a, b):
        return None
    if isinstance(a, dict) and isinstance(b, dict):
        if a and b and not set(a) & set(b):
            return path    # different shapes, such as an error against a value
        for k in list(a) + [k for k in b if k not in a]:
            if k not in a or k not in b:
                return f"{path}.{k}" if path else k
            sub = first_difference(a[k], b[k], f"{path}.{k}" if path else k)
            if sub is not None:
                return sub
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            sub = first_difference(x, y, f"{path}[{i}]")
            if sub is not None:
                return sub
        return f"{path}[{min(len(a), len(b))}]"
    return path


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
                "at": first_difference(expected, actual),
                **({"implementationError": impl[i]["error"]} if "error" in impl[i] else {}),
                **({"semanticsError": semantics[i]["error"]} if "error" in semantics[i] else {}),
            })
    return mismatches
