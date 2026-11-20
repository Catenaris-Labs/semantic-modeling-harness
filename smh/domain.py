"""Input domains described in JSON: enumeration, random generation, shrinking.

A domain file looks like:

    {
      "fields": {
        "decision": {"enum": ["allow", "deny"]},
        "hasAgent": {"bool": true},
        "retries":  {"int": [0, 2]},
        "guards":   {"list": {"of": {"bool": true}, "maxLen": 2}},
        "approval": {"optional": {"enum": ["granted", "rejected"]}},
        "steps":    {"list": {"of": {"union": {"tag": "op", "cases": {
                        "grant": {"tool": {"enum": ["a", "b"]}},
                        "reset": {}}}}, "maxLen": 3}},
        "name":     {"string": {}},
        "count":    {"int": [0, null]}
      },
      "observe": ["runs"]
    }

A domain is finite when every field is: then it can be enumerated in full, and
case n is always the same input. A field with no upper bound (an int range
with null, a string or list with no maxLen) makes the domain infinite; its
cases are then generated at random from a seed, with boundary values mixed in.

Every type can also shrink a value: propose smaller values from the same
domain, so a failing input found at random can be reduced to a small one.

Nothing here depends on the language of the code under test.
"""
from __future__ import annotations

import itertools
import json
import random
import sys
from typing import Any, Dict, Iterator, List, Optional


class DomainError(ValueError):
    pass


def _key(value: Any) -> str:
    """A strict identity for JSON values (true and 1 differ)."""
    return json.dumps(value, sort_keys=True)


class Type:
    """One field type. `count` is None when the type has infinitely many values."""

    def count(self) -> Optional[int]:
        raise NotImplementedError

    def nth(self, index: int) -> Any:
        """Value number `index`, for 0 <= index < count(). Finite types only."""
        raise NotImplementedError

    def random(self, rng: random.Random, size: int) -> Any:
        """A random value; `size` bounds how long strings and lists get."""
        raise NotImplementedError

    def smallest(self) -> Any:
        """The value shrinking aims for."""
        raise NotImplementedError

    def shrink(self, value: Any) -> Iterator[Any]:
        """Smaller values of this type, most promising first. Never `value` itself."""
        return iter(())


class Bool(Type):
    def count(self): return 2
    def nth(self, index): return [False, True][index]
    def random(self, rng, size): return rng.random() < 0.5
    def smallest(self): return False

    def shrink(self, value):
        if value is True:
            yield False


class Enum(Type):
    def __init__(self, vals: List[Any]):
        if not isinstance(vals, list) or not vals:
            raise DomainError("enum needs a non-empty list of values")
        keys = [_key(v) for v in vals]
        if len(set(keys)) != len(keys):
            raise DomainError(f"enum lists a value more than once: {vals!r}")
        self.vals, self.keys = vals, keys

    def count(self): return len(self.vals)
    def nth(self, index): return self.vals[index]
    def random(self, rng, size): return rng.choice(self.vals)
    def smallest(self): return self.vals[0]

    def shrink(self, value):
        k = _key(value)
        if k in self.keys:
            yield from self.vals[:self.keys.index(k)]


# Where integer semantics differ between languages: byte, 16/32/64-bit
# signed and unsigned limits, and the largest integer a double holds exactly.
_INT_EDGES = sorted({e for b in (7, 8, 15, 16, 31, 32, 53, 63, 64)
                     for e in (2 ** b - 1, 2 ** b, 2 ** b + 1, -(2 ** b), -(2 ** b) - 1)} | {0, 1, -1, 2, -2})


class Int(Type):
    def __init__(self, arg: Any):
        if not isinstance(arg, list) or len(arg) != 2:
            raise DomainError(f"int needs [low, high] (either may be null for no bound), got {arg!r}")
        lo, hi = arg
        for b in (lo, hi):
            if b is not None and (not isinstance(b, int) or isinstance(b, bool)):
                raise DomainError(f"int bounds must be integers or null, got {arg!r}")
        if lo is not None and hi is not None and lo > hi:
            raise DomainError(f"int range is empty: {arg!r}")
        self.lo, self.hi = lo, hi
        self.edges = [e for e in _INT_EDGES + [x for x in (lo, hi) if x is not None] if self._inside(e)]

    def _inside(self, v: int) -> bool:
        return (self.lo is None or v >= self.lo) and (self.hi is None or v <= self.hi)

    def count(self):
        return None if self.lo is None or self.hi is None else self.hi - self.lo + 1

    def nth(self, index): return self.lo + index

    def random(self, rng, size):
        if self.edges and rng.random() < 0.2:
            return rng.choice(self.edges)
        if self.lo is not None and self.hi is not None:
            return rng.randint(self.lo, self.hi)
        magnitude = rng.randint(0, max(size, 1)) if rng.random() < 0.8 else rng.randint(0, 2 ** rng.randint(1, 70))
        if self.lo is not None:
            return self.lo + magnitude
        if self.hi is not None:
            return self.hi - magnitude
        return magnitude if rng.random() < 0.5 else -magnitude

    def smallest(self):
        if self._inside(0):
            return 0
        return self.lo if self.lo is not None and self.lo > 0 else self.hi

    def shrink(self, value):
        target = self.smallest()
        seen = {value}
        d = value - target
        for c in (target, target + d // 2, value - (1 if d > 0 else -1)):
            if c not in seen and self._inside(c) and abs(c - target) < abs(d):
                seen.add(c)
                yield c


class Optional_(Type):
    def __init__(self, inner: Type):
        self.inner = inner

    def count(self):
        n = self.inner.count()
        return None if n is None else n + 1

    def nth(self, index): return None if index == 0 else self.inner.nth(index - 1)
    def random(self, rng, size): return None if rng.random() < 0.15 else self.inner.random(rng, size)
    def smallest(self): return None

    def shrink(self, value):
        if value is not None:
            yield None
            yield from self.inner.shrink(value)


def _lengths(lo: int, hi: Optional[int], rng: random.Random, size: int) -> int:
    top = lo + max(size, 0) if hi is None else min(hi, lo + max(size, 0))
    return rng.randint(lo, max(lo, top))


def _sequence_shrinks(items: List[Any], min_len: int, shrink_item) -> Iterator[List[Any]]:
    """Shorter sequences first, then the same length with one item shrunk."""
    n = len(items)
    if n > min_len:
        yield items[:min_len]
        if n // 2 > min_len:
            yield items[:n // 2]
            yield items[n - n // 2:]
        for i in range(n):
            yield items[:i] + items[i + 1:]
    for i, item in enumerate(items):
        for smaller in shrink_item(item):
            yield items[:i] + [smaller] + items[i + 1:]


class List_(Type):
    def __init__(self, arg: Dict[str, Any]):
        if not isinstance(arg, dict) or "of" not in arg:
            raise DomainError('list needs {"of": T} and optionally "minLen" and "maxLen"')
        self.of = parse(arg["of"])
        self.min_len = arg.get("minLen", 0)
        self.max_len = arg.get("maxLen")
        if self.max_len is not None and self.max_len < self.min_len:
            raise DomainError(f"list has maxLen below minLen: {arg!r}")

    def count(self):
        c = self.of.count()
        if c is None or self.max_len is None:
            return None
        return sum(c ** n for n in range(self.min_len, self.max_len + 1))

    def nth(self, index):
        c = self.of.count()
        n = self.min_len
        while index >= c ** n:
            index -= c ** n
            n += 1
        digits = []
        for _ in range(n):
            index, r = divmod(index, c)
            digits.append(r)
        return [self.of.nth(d) for d in reversed(digits)]

    def random(self, rng, size):
        return [self.of.random(rng, size) for _ in range(_lengths(self.min_len, self.max_len, rng, size))]

    def smallest(self): return [self.of.smallest() for _ in range(self.min_len)]

    def shrink(self, value):
        return _sequence_shrinks(value, self.min_len, self.of.shrink)


# Characters that languages count, escape or compare differently: whitespace
# and control characters, quotes, a combining accent, a zero-width space, a
# character outside the BMP (two UTF-16 units in JavaScript), and CJK.
_CHAR_EDGES = [" ", "\n", "\t", "\u0000", '"', "\\", "é", "é", "​", "中", "😀"]
_PLAIN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


class String(Type):
    def __init__(self, arg: Dict[str, Any]):
        if not isinstance(arg, dict):
            raise DomainError('string needs an object, e.g. {} or {"alphabet": "ab", "maxLen": 3}')
        self.alphabet = arg.get("alphabet")
        if self.alphabet is not None and (not isinstance(self.alphabet, str) or not self.alphabet):
            raise DomainError("string alphabet must be a non-empty string")
        self.min_len = arg.get("minLen", 0)
        self.max_len = arg.get("maxLen")
        self.chars = List_({"of": {"enum": list(dict.fromkeys(self.alphabet))}, "minLen": self.min_len,
                            "maxLen": self.max_len}) if self.alphabet else None

    def count(self):
        return self.chars.count() if self.chars else None

    def nth(self, index): return "".join(self.chars.nth(index))

    def random(self, rng, size):
        n = _lengths(self.min_len, self.max_len, rng, size)
        if self.alphabet:
            return "".join(rng.choice(self.alphabet) for _ in range(n))
        return "".join(rng.choice(_CHAR_EDGES) if rng.random() < 0.15 else rng.choice(_PLAIN) for _ in range(n))

    def smallest(self):
        return (self.alphabet or "a")[0] * self.min_len

    def shrink(self, value):
        first = (self.alphabet or "a")[0]
        for items in _sequence_shrinks(list(value), self.min_len, lambda ch: [first] if ch != first else []):
            yield "".join(items)


class Record(Type):
    def __init__(self, fields: Dict[str, Any]):
        if not isinstance(fields, dict):
            raise DomainError(f"record needs an object of field types, got {fields!r}")
        self.names = list(fields)
        self.types = [parse(fields[n]) for n in self.names]

    def count(self):
        total = 1
        for t in self.types:
            c = t.count()
            if c is None:
                return None
            total *= c
        return total

    def nth(self, index):
        # The last field varies fastest, like itertools.product.
        picked = []
        for t in reversed(self.types):
            index, r = divmod(index, t.count())
            picked.append(t.nth(r))
        return dict(zip(self.names, reversed(picked)))

    def random(self, rng, size): return {n: t.random(rng, size) for n, t in zip(self.names, self.types)}
    def smallest(self): return {n: t.smallest() for n, t in zip(self.names, self.types)}

    def shrink(self, value):
        for n, t in zip(self.names, self.types):
            for smaller in t.shrink(value[n]):
                yield {**value, n: smaller}


class Union(Type):
    """A tagged union: {"union": {"tag": "op", "cases": {"push": {...fields}, "pop": {}}}}.

    Values look like {"op": "push", ...fields}. Lists of unions describe
    sequences of operations, for stateful checks.
    """

    def __init__(self, arg: Dict[str, Any]):
        if not isinstance(arg, dict) or not isinstance(arg.get("cases"), dict) or not arg["cases"]:
            raise DomainError('union needs {"cases": {"name": {fields}, ...}} and optionally "tag" and "weights"')
        self.tag = arg.get("tag", "tag")
        self.names = list(arg["cases"])
        self.cases = [Record(arg["cases"][n]) for n in self.names]
        for n, rec in zip(self.names, self.cases):
            if self.tag in rec.names:
                raise DomainError(f'union case {n!r} has a field named like the tag {self.tag!r}')
        # How often each case is drawn in random cases (default 1 each); enumeration ignores it.
        weights = arg.get("weights")
        self.weights: Optional[List[float]] = None
        if weights is not None:
            if not isinstance(weights, dict) or any(k not in self.names for k in weights):
                raise DomainError(f"union weights must map case names to numbers, got {weights!r}")
            ws = [weights.get(n, 1) for n in self.names]
            if any(isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0 for w in ws) or not any(ws):
                raise DomainError(f"union weights must be non-negative numbers, not all zero: {weights!r}")
            self.weights = [float(w) for w in ws]

    def _wrap(self, i: int, fields: Dict[str, Any]) -> Dict[str, Any]:
        return {self.tag: self.names[i], **fields}

    def count(self):
        counts = [c.count() for c in self.cases]
        return None if None in counts else sum(counts)

    def nth(self, index):
        for i, rec in enumerate(self.cases):
            if index < rec.count():
                return self._wrap(i, rec.nth(index))
            index -= rec.count()
        raise IndexError(index)

    def random(self, rng, size):
        if self.weights is None:
            i = rng.randrange(len(self.cases))
        else:
            i = rng.choices(range(len(self.cases)), weights=self.weights)[0]
        return self._wrap(i, self.cases[i].random(rng, size))

    def smallest(self): return self._wrap(0, self.cases[0].smallest())

    def shrink(self, value):
        i = self.names.index(value[self.tag])
        for j in range(i):
            yield self._wrap(j, self.cases[j].smallest())
        fields = {k: v for k, v in value.items() if k != self.tag}
        for smaller in self.cases[i].shrink(fields):
            yield self._wrap(i, smaller)


def parse(spec: Any) -> Type:
    if not isinstance(spec, dict) or len(spec) != 1:
        raise DomainError(f"a field type must be an object with exactly one key, got {spec!r}")
    kind, arg = next(iter(spec.items()))
    if kind == "bool":
        return Bool()
    if kind == "enum":
        return Enum(arg)
    if kind == "int":
        return Int(arg)
    if kind == "optional":
        return Optional_(parse(arg))
    if kind == "list":
        return List_(arg)
    if kind == "string":
        return String(arg)
    if kind == "record":
        return Record(arg)
    if kind == "union":
        return Union(arg)
    raise DomainError(f"unknown field type {kind!r}")


def _distinct_indices(total: int, count: int, rng: random.Random) -> List[int]:
    if total <= sys.maxsize:
        return rng.sample(range(total), min(count, total))
    picked: set = set()
    while len(picked) < count:
        picked.add(rng.randrange(total))
    return list(picked)


class Domain:
    # Strings and lists grow up to this length over a run of random cases.
    MAX_SIZE = 30

    def __init__(self, raw: Dict[str, Any]):
        if "fields" not in raw or not raw["fields"]:
            raise DomainError('domain needs a non-empty "fields" object')
        observe = raw.get("observe", [])
        if not isinstance(observe, list):
            raise DomainError('"observe" must be a list of output field names')
        self.record = Record(raw["fields"])
        self.names = self.record.names
        # Output fields the semantic model is compared on. A domain checked
        # only by a judge may leave this out.
        self.observe: List[str] = list(observe)
        # The field holding a sequence of operations, if any: a precondition
        # can name a step of it that is not allowed, and smh drops that step.
        self.steps: Optional[str] = raw.get("steps")
        if self.steps is not None:
            if self.steps not in self.names:
                raise DomainError(f'"steps" names {self.steps!r}, which is not a field')
            if not isinstance(self.record.types[self.names.index(self.steps)], List_):
                raise DomainError(f'"steps" names {self.steps!r}, which is not a list')

    @classmethod
    def load(cls, path: str) -> "Domain":
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    def size(self) -> Optional[int]:
        """Number of cases, or None when the domain is infinite."""
        return self.record.count()

    @property
    def finite(self) -> bool:
        return self.size() is not None

    def cases(self) -> Iterator[Dict[str, Any]]:
        """Every input, as {"id": n, "input": {...}}. Finite domains only."""
        total = self.size()
        if total is None:
            raise DomainError("this domain is infinite, so it cannot be enumerated; use --sample N")
        for i in range(total):
            yield {"id": i, "input": self.record.nth(i)}

    def sample(self, count: int, seed: int) -> Iterator[Dict[str, Any]]:
        """`count` inputs chosen by `seed`; the same seed gives the same cases.

        In a finite domain these are distinct cases, numbered as in `cases()`.
        In an infinite one they are generated, numbered 0..count-1, and grow
        from small to MAX_SIZE over the run. Generated cases are distinct too:
        a repeat is drawn again, so "N cases" means N different inputs (fewer
        only if the domain keeps producing repeats).
        """
        total = self.size()
        if total is not None:
            rng = random.Random(seed)
            for i in sorted(_distinct_indices(total, count, rng)):
                yield {"id": i, "input": self.record.nth(i)}
            return
        for i, value in enumerate(itertools.islice(self.generate(seed, count), count)):
            yield {"id": i, "input": value}

    def generate(self, seed: int, planned: int) -> Iterator[Dict[str, Any]]:
        """Distinct random inputs, without end. Sizes grow over the first
        `planned` draws, then stay at MAX_SIZE. Stops only when the domain
        keeps producing repeats."""
        rng = random.Random(seed)
        seen: set = set()
        attempts = 0
        while attempts < max(planned, len(seen)) * 20:
            # Grow with draws, not with distinct cases, so repeats at a small
            # size (there are only so many short lists) push the size up.
            size = min(self.MAX_SIZE, 1 + (attempts * self.MAX_SIZE) // max(planned, 1))
            attempts += 1
            value = self.record.random(rng, size)
            key = _key(value)
            if key in seen:
                continue
            seen.add(key)
            yield value

    def shrink(self, value: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
        return self.record.shrink(value)
