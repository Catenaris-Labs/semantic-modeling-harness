"""Recorded cases: inputs and answers captured from runs of the real system.

A domain generates inputs and the implementations answer them. For a whole
system (a browser session, a host process, a service), neither is practical:
the inputs are what happened in a real run, and the answers are what the
system showed. A config can name a JSON Lines file of such runs instead of a
domain:

    {"name": "stop during approval", "input": {"steps": [...]}, "output": {"steps": [...]}}

one per line (`"error"` in place of `"output"` when the run failed as a
whole). smh sends each input to the semantic model (or the judge) and
compares its answer with the recorded output, as if the recording were one
more implementation. Recorded inputs cannot be shrunk; live implementations
listed next to the recording run on the same inputs.
"""
from __future__ import annotations

import json
import random
from typing import Any, Dict, Iterator, List, Optional

from .domain import Domain, DomainError

# The command that stands for the recorded answers among the implementations.
RECORDED = "<recorded>"
DEFAULT_NAME = "recorded"
# Comparison settings a config with "cases" gives at the top level.
COMPARE_KEYS = ("observe", "tolerance", "signedZero", "compareErrors")


class RecordedCases:
    """The cases of a recording, with the comparison settings a domain would
    carry; enough of `Domain` for check and its report."""

    def __init__(self, path: str, compare: Dict[str, Any]):
        self.path = path
        self.inputs: List[Dict[str, Any]] = []
        self.answers: Dict[int, Dict[str, Any]] = {}
        self.names: Dict[int, str] = {}
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError as e:
                    raise DomainError(f"{path}:{n}: not JSON: {e}")
                if not isinstance(rec, dict) or not isinstance(rec.get("input"), dict):
                    raise DomainError(f'{path}:{n}: each line needs an "input" object')
                if ("output" in rec) == ("error" in rec):
                    raise DomainError(f'{path}:{n}: each line needs exactly one of "output" (an object) and "error"')
                if "output" in rec and not isinstance(rec["output"], dict):
                    raise DomainError(f'{path}:{n}: "output" must be an object')
                i = len(self.inputs)
                self.inputs.append(rec["input"])
                answer = {"id": i, "output": rec["output"]} if "output" in rec else {"id": i, "error": str(rec["error"])}
                self.answers[i] = answer
                self.names[i] = str(rec["name"]) if "name" in rec else f"line {n}"
        if not self.inputs:
            raise DomainError(f"{path}: no recorded cases")
        # The comparison settings, validated as a domain validates them.
        settings = Domain({"fields": {"_": {"enum": [0]}}, **compare})
        self.observe: List[str] = settings.observe
        self.tolerance = settings.tolerance
        self.compare_errors = settings.compare_errors
        self.steps: Optional[str] = None
        self.finite = True

    def size(self) -> int:
        return len(self.inputs)

    def cases(self) -> Iterator[Dict[str, Any]]:
        for i, inp in enumerate(self.inputs):
            yield {"id": i, "input": inp}

    def sample(self, count: int, seed: int) -> Iterator[Dict[str, Any]]:
        picked = sorted(random.Random(seed).sample(range(len(self.inputs)), min(count, len(self.inputs))))
        for i in picked:
            yield {"id": i, "input": self.inputs[i]}

    def shrink(self, value: Any) -> Iterator[Any]:
        return iter(())     # what happened cannot be made smaller
