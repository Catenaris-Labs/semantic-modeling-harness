"""Baselines: differences already known and accepted.

Once every counterexample of a check has been classified, some differences
are known: a documented divergence between implementations, a bug reported
but not yet fixed. They should not fail every later run, and they should not
stop mutation testing, which needs a check that passes.

A baseline is a report from an earlier `smh check --report`. A failure that
appears in it with the same input and the same answers is known; anything
else is new. A report written by a run that itself used a baseline lists the
known failures it saw (`knownMismatches`, `knownRejections`), so it can serve
as the next baseline. A known input whose answers changed is new too, so a mutant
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
            mismatches = res.get("mismatches", []) + res.get("knownMismatches", [])
            rejections = res.get("rejections", []) + res.get("knownRejections", [])
            self.known[name] = {
                "mismatch": {signature(m, "mismatch") for m in mismatches},
                "rejection": {signature(r, "rejection") for r in rejections},
            }

    def has(self, name: str) -> bool:
        return name in self.known

    def names(self) -> List[str]:
        return list(self.known)

    def split(self, name: str, failures: List[Dict[str, Any]],
              kind: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """(the new failures, the known ones)."""
        known = self.known.get(name, {}).get(kind, set())
        new, old = [], []
        for f in failures:
            (old if signature(f, kind) in known else new).append(f)
        return new, old

    def size(self, name: str) -> int:
        k = self.known.get(name, {})
        return len(k.get("mismatch", ())) + len(k.get("rejection", ()))


def load(path: Optional[str]) -> Optional[Baseline]:
    return Baseline(path) if path else None
