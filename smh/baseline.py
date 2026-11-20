"""Baselines: differences already known and accepted.

Once every counterexample of a check has been classified, some differences
are known: a documented divergence between implementations, a bug reported
but not yet fixed. They should not fail every later run, and they should not
stop mutation testing, which needs a check that passes.

A baseline is a report from an earlier `smh check --report`. A failure that
appears in it with the same input and the same answers is known; anything
else is new. A known input whose answers changed is new too, so a mutant
that changes behavior on a known-bad input is still detected.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set, Tuple


def _key(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def signature(failure: Dict[str, Any], kind: str) -> str:
    """What identifies a failure across runs: its input and the answers that differed."""
    if kind == "mismatch":
        return _key({"input": failure["input"], "semantics": failure["semantics"],
                     "implementation": failure["implementation"]})
    return _key({"input": failure["input"], "implementation": failure["implementation"]})


class Baseline:
    def __init__(self, path: str):
        with open(path, encoding="utf-8") as f:
            report = json.load(f)
        if not isinstance(report, dict) or "results" not in report:
            raise ValueError(f"{path} is not an smh check report (no \"results\")")
        self.path = path
        self.known: Dict[str, Dict[str, Set[str]]] = {}
        for name, res in report["results"].items():
            if res.get("truncated"):
                raise ValueError(f"{path}: the results for {name!r} were truncated, so they cannot serve as a "
                                 "baseline; rerun with fewer failures (--sample, --domain) or fix some first")
            self.known[name] = {
                "mismatch": {signature(m, "mismatch") for m in res.get("mismatches", [])},
                "rejection": {signature(r, "rejection") for r in res.get("rejections", [])},
            }

    def split(self, name: str, failures: List[Dict[str, Any]], kind: str) -> Tuple[List[Dict[str, Any]], int]:
        """(the new failures, how many were known)."""
        known = self.known.get(name, {}).get(kind, set())
        new = [f for f in failures if signature(f, kind) not in known]
        return new, len(failures) - len(new)

    def size(self, name: str) -> int:
        k = self.known.get(name, {})
        return len(k.get("mismatch", ())) + len(k.get("rejection", ()))


def load(path: Optional[str]) -> Optional[Baseline]:
    return Baseline(path) if path else None
