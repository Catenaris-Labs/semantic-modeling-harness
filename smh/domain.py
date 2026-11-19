"""Finite input domains described in JSON, and their enumeration.

A domain file looks like:

    {
      "fields": {
        "decision": {"enum": ["allow", "deny"]},
        "hasAgent": {"bool": true},
        "retries":  {"int": [0, 2]},
        "guards":   {"list": {"of": {"bool": true}, "maxLen": 2}},
        "approval": {"optional": {"enum": ["granted", "rejected"]}}
      },
      "observe": ["runs"]
    }

Every field type has a finite set of values, so the whole domain can be
enumerated. Nothing here depends on the language of the code under test.
"""
from __future__ import annotations

import itertools
import json
import random
from typing import Any, Dict, Iterator, List


class DomainError(ValueError):
    pass


def values(spec: Dict[str, Any]) -> List[Any]:
    """All values of one field type, in a stable order."""
    if not isinstance(spec, dict) or len(spec) != 1:
        raise DomainError(f"a field type must be an object with exactly one key, got {spec!r}")
    kind, arg = next(iter(spec.items()))
    if kind == "bool":
        return [False, True]
    if kind == "enum":
        if not isinstance(arg, list) or not arg:
            raise DomainError("enum needs a non-empty list of values")
        return list(arg)
    if kind == "int":
        lo, hi = arg
        if lo > hi:
            raise DomainError(f"int range is empty: {arg!r}")
        return list(range(lo, hi + 1))
    if kind == "optional":
        return [None] + values(arg)
    if kind == "list":
        inner = values(arg["of"])
        out: List[Any] = []
        for n in range(arg.get("minLen", 0), arg["maxLen"] + 1):
            out.extend(list(combo) for combo in itertools.product(inner, repeat=n))
        return out
    if kind == "record":
        names = list(arg)
        per_field = [values(arg[name]) for name in names]
        return [dict(zip(names, combo)) for combo in itertools.product(*per_field)]
    raise DomainError(f"unknown field type {kind!r}")


class Domain:
    def __init__(self, raw: Dict[str, Any]):
        if "fields" not in raw or not raw["fields"]:
            raise DomainError('domain needs a non-empty "fields" object')
        observe = raw.get("observe", [])
        if not isinstance(observe, list):
            raise DomainError('"observe" must be a list of output field names')
        self.names = list(raw["fields"])
        self.per_field = [values(raw["fields"][name]) for name in self.names]
        # Output fields the semantic model is compared on. A domain checked
        # only by a judge may leave this out.
        self.observe: List[str] = list(observe)

    @classmethod
    def load(cls, path: str) -> "Domain":
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    def size(self) -> int:
        total = 1
        for vs in self.per_field:
            total *= len(vs)
        return total

    def cases(self) -> Iterator[Dict[str, Any]]:
        """Every input, as {"id": n, "input": {...}}."""
        for i, combo in enumerate(itertools.product(*self.per_field)):
            yield {"id": i, "input": dict(zip(self.names, combo))}

    def sample(self, count: int, seed: int) -> Iterator[Dict[str, Any]]:
        """`count` distinct inputs chosen by `seed`; the same seed gives the same cases."""
        total = self.size()
        rng = random.Random(seed)
        for i in sorted(rng.sample(range(total), min(count, total))):
            yield {"id": i, "input": self._at(i)}

    def _at(self, index: int) -> Dict[str, Any]:
        picked = []
        for vs in reversed(self.per_field):
            index, r = divmod(index, len(vs))
            picked.append(vs[r])
        return dict(zip(self.names, reversed(picked)))
