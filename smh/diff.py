"""Compare what the semantic model predicts with what the code does."""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Tuple


def view(answer: Dict[str, Any], observe: List[str], compare_errors: bool = False) -> Any:
    """The part of an answer that counts for comparison.

    A field the subject did not write is left out, so it never looks the same
    as a field written as null. Errors all look alike, unless `compare_errors`:
    then their text counts too (have both sides report, say, the class name).
    """
    if "error" in answer:
        return {"error": answer["error"] if compare_errors else True}
    out = answer["output"]
    return {name: out[name] for name in observe if name in out}


# How numbers compare in one observed field: absolute and relative tolerance,
# and whether -0.0 differs from 0.
Tolerance = Tuple[float, float, bool]

# Non-finite doubles as JSON strings (see domain.SPECIAL_FLOATS): Lean writes
# NaN as "NaN", Python's json writes it as a NaN token; both mean the same.
_SPECIAL = {"NaN": "nan", "Infinity": "inf", "-Infinity": "-inf"}


def _nonfinite(x: Any) -> Optional[str]:
    if isinstance(x, float) and not math.isfinite(x):
        return "nan" if math.isnan(x) else ("inf" if x > 0 else "-inf")
    if isinstance(x, str) and x in _SPECIAL:
        return _SPECIAL[x]
    return None


def same(a: Any, b: Any, tol: Optional[Tolerance] = None) -> bool:
    """JSON equality without Python's conveniences.

    Python treats True == 1 and False == 0, but in JSON `true` and `1` are
    different values, and an implementation that answers 1 where the semantic
    model answers true does not agree with it. Numbers still compare by value, so
    1 and 1.0 are the same (JavaScript cannot tell them apart); with `tol`
    (absolute, relative, signed zero) they need only be that close, and with
    signed zero -0.0 differs from 0 and 0.0. Two NaNs agree, and a non-finite
    double agrees with its string form ("NaN", "Infinity").
    """
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    na, nb = _nonfinite(a), _nonfinite(b)
    if na is not None or nb is not None:
        return na == nb
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if tol is None:
            return a == b
        if tol[2] and a == 0 and b == 0:
            return math.copysign(1.0, a) == math.copysign(1.0, b)
        return math.isclose(a, b, abs_tol=tol[0], rel_tol=tol[1])
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y, tol) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def views_same(a: Dict[str, Any], b: Dict[str, Any], tolerance: Optional[Dict[str, Tolerance]] = None) -> bool:
    """Two views of answers agree, each observed field with its own tolerance."""
    tolerance = tolerance or {}
    return a.keys() == b.keys() and all(same(a[k], b[k], tolerance.get(k)) for k in a)


def first_difference(a: Any, b: Any, path: str = "",
                     tolerance: Optional[Dict[str, Tolerance]] = None, tol: Optional[Tolerance] = None) -> Optional[str]:
    """Where two JSON values first differ, as a path like `steps[2].runs`.

    None when they are the same. For a sequence of steps this names the first
    step that went wrong. `tolerance` applies per top-level field.
    """
    top = not path
    if (views_same(a, b, tolerance) if top and isinstance(a, dict) and isinstance(b, dict) else same(a, b, tol)):
        return None
    if isinstance(a, dict) and isinstance(b, dict):
        if a and b and not set(a) & set(b):
            return path    # different shapes, such as an error against a value
        for k in list(a) + [k for k in b if k not in a]:
            if k not in a or k not in b:
                return f"{path}.{k}" if path else k
            sub_tol = (tolerance or {}).get(k) if top else tol
            sub = first_difference(a[k], b[k], f"{path}.{k}" if path else k, None, sub_tol)
            if sub is not None:
                return sub
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            sub = first_difference(x, y, f"{path}[{i}]", None, tol)
            if sub is not None:
                return sub
        return f"{path}[{min(len(a), len(b))}]"
    return path


def diff(cases: Iterable[Dict[str, Any]], semantics: Dict[int, Dict[str, Any]],
         impl: Dict[int, Dict[str, Any]], observe: List[str],
         tolerance: Optional[Dict[str, Tolerance]] = None, compare_errors: bool = False) -> List[Dict[str, Any]]:
    """Every case where the two sides disagree on an observed field."""
    mismatches = []
    for case in cases:
        i = case["id"]
        expected, actual = view(semantics[i], observe, compare_errors), view(impl[i], observe, compare_errors)
        if not views_same(expected, actual, tolerance):
            mismatches.append({
                "id": i,
                "input": case["input"],
                "semantics": expected,
                "implementation": actual,
                "at": first_difference(expected, actual, tolerance=tolerance),
                **({"implementationError": impl[i]["error"]} if "error" in impl[i] else {}),
                **({"semanticsError": semantics[i]["error"]} if "error" in semantics[i] else {}),
            })
    return mismatches
