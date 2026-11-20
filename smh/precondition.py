"""Preconditions: which inputs the code under test is meant to accept.

A domain lists what each field can hold, field by field. Some inputs are still
not meaningful: an index past the end of a list, a write to a file that is not
open. Checking those would only report "the implementation rejected an input
it was never meant to take".

A precondition is a subject like the semantic model, usually the same program
with an argument, since it is part of the specification:

    harness -> precondition   {"id": 7, "input": {...}}
    precondition -> harness   {"id": 7, "valid": true}
                              {"id": 7, "valid": false, "reason": "..."}
                              {"id": 7, "valid": false, "step": 3, "reason": "..."}

Invalid inputs are left out. For a domain with a sequence of operations
(`"steps"` in the domain file), an answer naming a `step` asks smh to drop that
step: the shortened input is asked about again, until it is valid. Every valid
sequence is then kept unchanged and every invalid one becomes a valid one, so
an exhaustive run still covers exactly the valid sequences.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from .domain import Domain
from .runner import DEFAULT_TIMEOUT, SubjectError, run_subject

# One more round for each step dropped; longer sequences than this are not repaired further.
MAX_REPAIR_ROUNDS = 64


def _key(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


class Stats:
    def __init__(self) -> None:
        self.asked = 0        # inputs the precondition was asked about (before repair)
        self.valid = 0        # inputs kept (some of them repaired)
        self.repaired = 0     # inputs that became valid by dropping steps
        self.invalid = 0      # inputs left out
        self.duplicates = 0   # repaired inputs equal to one already kept
        self.reasons: Dict[str, int] = {}

    def as_dict(self) -> Dict[str, Any]:
        top = sorted(self.reasons.items(), key=lambda kv: -kv[1])[:5]
        return {"asked": self.asked, "valid": self.valid, "repaired": self.repaired, "invalid": self.invalid,
                "duplicates": self.duplicates, "reasons": dict(top)}


class Precondition:
    def __init__(self, command: str, domain: Domain, cwd: Optional[str] = None,
                 timeout: float = DEFAULT_TIMEOUT):
        self.command = command
        self.domain = domain
        self.cwd = cwd
        self.timeout = timeout

    def keep(self, cases: List[Dict[str, Any]], stats: Optional[Stats] = None,
             locate: bool = True, seen: Optional[set] = None,
             exhaustive: bool = False) -> List[Dict[str, Any]]:
        """The valid cases among `cases`, repaired where the domain allows, without duplicates.

        `seen` carries the inputs already kept across calls. With `exhaustive`
        (`cases` is part of a full enumeration), nothing needs remembering:
        enumerated cases are distinct, and a repaired sequence that is still
        in the domain is enumerated on its own anyway, so it is a duplicate.
        """
        stats = stats if stats is not None else Stats()
        stats.asked += len(cases)
        steps = self.domain.steps
        kept: List[Dict[str, Any]] = []
        repaired_ids = set()
        pending = list(cases)
        for _ in range(MAX_REPAIR_ROUNDS):
            if not pending:
                break
            answers = run_subject(self.command, pending, cwd=self.cwd, timeout=self.timeout,
                                  answer_keys=("valid",), locate=locate)
            following = []
            for case in pending:
                answer = answers[case["id"]]
                valid = answer["valid"]
                if not isinstance(valid, bool):
                    raise SubjectError(f'precondition {self.command!r} answered case {case["id"]} with '
                                       f'"valid": {json.dumps(valid)}; expected true or false')
                if valid:
                    kept.append(case)
                    continue
                step = answer.get("step")
                seq = case["input"].get(steps) if steps else None
                if (steps is not None and isinstance(step, int) and not isinstance(step, bool)
                        and isinstance(seq, list) and 0 <= step < len(seq)):
                    shorter = {**case["input"], steps: seq[:step] + seq[step + 1:]}
                    following.append({"id": case["id"], "input": shorter})
                    repaired_ids.add(case["id"])
                else:
                    reason = str(answer.get("reason", "")) or "no reason given"
                    stats.reasons[reason] = stats.reasons.get(reason, 0) + 1
                    stats.invalid += 1
            pending = following
        stats.invalid += len(pending)

        seen = seen if seen is not None else set()
        unique = []
        for case in sorted(kept, key=lambda c: c["id"]):
            repaired = case["id"] in repaired_ids
            if exhaustive:
                if not repaired:
                    unique.append(case)
                    continue
                if self._in_domain(case["input"]):
                    stats.duplicates += 1
                    continue
            k = _key(case["input"])
            if k in seen:
                stats.duplicates += 1
                continue
            seen.add(k)
            unique.append(case)
            if repaired:
                stats.repaired += 1
        stats.valid += len(unique)
        return unique

    def _in_domain(self, value: Dict[str, Any]) -> bool:
        """Is a repaired input still in the domain? Only its sequence got shorter."""
        seq_type = self.domain.record.types[self.domain.names.index(self.domain.steps)]
        n = len(value[self.domain.steps])
        return n >= seq_type.min_len and (seq_type.max_len is None or n <= seq_type.max_len)

    def keep_inputs(self, inputs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Valid (possibly repaired) versions of `inputs`, for shrinking. Never raises:
        a precondition that fails here just means no candidate is usable."""
        try:
            kept = self.keep([{"id": i, "input": v} for i, v in enumerate(inputs)], locate=False)
        except SubjectError:
            return []
        return [c["input"] for c in kept]


def valid_batches(pre: Precondition, cases: Iterable[Dict[str, Any]], batch: int, exhaustive: bool,
                  stats: Stats) -> Iterator[List[Dict[str, Any]]]:
    """The valid cases among `cases` (a finite domain, enumerated or sampled),
    in batches, keeping their ids. Memory stays bounded for an exhaustive run:
    there `seen` only ever holds repaired inputs that fell outside the domain."""
    seen: set = set()
    for chunk in batches(cases, batch):
        kept = pre.keep(chunk, stats, seen=seen, exhaustive=exhaustive)
        if kept:
            yield kept


def batches(items: Iterable[Dict[str, Any]], size: int) -> Iterator[List[Dict[str, Any]]]:
    chunk: List[Dict[str, Any]] = []
    for item in items:
        chunk.append(item)
        if len(chunk) >= size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def valid_cases(pre: Precondition, domain: Domain, count: int, seed: int) -> Tuple[List[Dict[str, Any]], Stats]:
    """For an infinite domain: generated cases until `count` are valid, numbered 0..count-1."""
    stats = Stats()
    source: Iterator[Dict[str, Any]] = domain.generate(seed, count)
    found: List[Dict[str, Any]] = []
    seen = set()
    exhausted = False
    while len(found) < count and not exhausted and stats.asked < count * 50:
        # Ask about as many as should yield the missing valid cases, at the valid rate seen so far.
        rate = max(stats.valid / stats.asked, 0.02) if stats.asked else 1.0
        want = int((count - len(found)) / rate) + (16 if stats.asked else 0)
        batch = []
        for value in source:
            batch.append({"id": len(batch), "input": value})
            if len(batch) >= want:
                break
        else:
            exhausted = True
        if not batch:
            break
        for case in pre.keep(batch, stats):
            k = _key(case["input"])
            if k in seen:
                stats.duplicates += 1
                stats.valid -= 1
                continue
            seen.add(k)
            found.append({"id": len(found), "input": case["input"]})
            if len(found) >= count:
                break
    stats.valid = len(found)
    return found, stats
