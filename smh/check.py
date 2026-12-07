"""Checking one implementation, and shrinking the counterexamples it fails on."""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import judge as judge_mod
from .diff import diff
from .domain import Domain
from .recorded import RECORDED
from .runner import DEFAULT_TIMEOUT, SubjectError, run_subject

Failures = List[Dict[str, Any]]


def _key(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def size_of(failure: Dict[str, Any]) -> Tuple[int, int]:
    """Smaller inputs make better counterexamples; show them first."""
    shown = failure.get("shrunk", failure)
    return len(json.dumps(shown["input"], ensure_ascii=False)), failure["id"]


class Checker:
    def __init__(self, domain: Domain, semantics_cmd: Optional[str], judge_cmd: Optional[str], cwd: str,
                 timeout: float = DEFAULT_TIMEOUT, precondition: Optional[Any] = None,
                 recorded: Optional[Any] = None):
        self.domain = domain
        # Recorded cases (smh.recorded.RecordedCases): their answers stand in
        # for the implementation whose command is RECORDED.
        self.recorded = recorded
        # Shrinking only proposes inputs this precondition accepts.
        self.precondition = precondition
        self.timeout = timeout
        self.semantics_cmd = semantics_cmd
        self.judge_cmd = judge_cmd
        self.cwd = cwd
        # The environment of each implementation's processes, by command
        # (coverage sets it); others inherit smh's.
        self.envs: Dict[str, Dict[str, str]] = {}

    def run_semantics(self, cases: List[Dict[str, Any]],
                      locate: bool = True) -> Optional[Dict[int, Dict[str, Any]]]:
        if self.semantics_cmd is None:
            return None
        return run_subject(self.semantics_cmd, cases, cwd=self.cwd, timeout=self.timeout, locate=locate)

    def run(self, impl_cmd: str, cases: List[Dict[str, Any]],
            semantics: Optional[Dict[int, Dict[str, Any]]] = None,
            locate: bool = True) -> Tuple[Failures, Failures]:
        """(mismatches with the semantic model, answers the judge rejects).

        `locate` narrows a subject crash down to one case; shrinking turns it
        off, since a crash there only means a candidate is not usable.
        """
        if semantics is None:
            semantics = self.run_semantics(cases, locate)
        if impl_cmd == RECORDED:
            impl = {c["id"]: self.recorded.answers[c["id"]] for c in cases}
        else:
            impl = run_subject(impl_cmd, cases, cwd=self.cwd, timeout=self.timeout, locate=locate,
                               env=self.envs.get(impl_cmd))
        mismatches = (diff(cases, semantics, impl, self.domain.observe, self.domain.tolerance,
                            self.domain.compare_errors)
                      if semantics is not None else [])
        rejected = (judge_mod.rejections(self.judge_cmd, cases, impl, cwd=self.cwd,
                                         timeout=self.timeout, locate=locate)
                    if self.judge_cmd is not None else [])
        if self.recorded is not None:
            for f in mismatches + rejected:
                f["case"] = self.recorded.names[f["id"]]
        return mismatches, rejected

    def shrink(self, impl_cmd: str, failures: Failures, kind: str,
               rounds: int = 60, per_input: int = 100,
               new_only: Optional[Callable[[Failures, str], Failures]] = None) -> None:
        """Reduce each failure's input while it still fails the same way.

        Each round tries up to `per_input` smaller candidates for every input
        still shrinking, in one batch per subject, and keeps the first one
        that still fails. A shrunk counterexample is attached as
        failure["shrunk"]; the original stays as it was. `new_only` drops
        failures a baseline already knows, so a new failure never shrinks
        into a known one.
        """
        pick = 0 if kind == "mismatch" else 1

        def failing(cases: List[Dict[str, Any]]) -> Failures:
            found = self.run(impl_cmd, cases, locate=False)[pick]
            return new_only(found, kind) if new_only is not None else found
        current = [f["input"] for f in failures]
        active = list(range(len(failures)))
        for _ in range(rounds):
            batch: List[Dict[str, Any]] = []
            owner: List[int] = []
            for k in active:
                seen = {_key(current[k])}
                for cand in self.domain.shrink(current[k]):
                    if _key(cand) in seen:
                        continue
                    seen.add(_key(cand))
                    batch.append(cand)
                    owner.append(k)
                    if len(seen) > per_input:
                        break
            if self.precondition is not None and batch:
                try:
                    kept = self.precondition.keep([{"id": i, "input": c} for i, c in enumerate(batch)],
                                                  locate=False)
                except SubjectError:
                    break
                filtered = [(c["input"], owner[c["id"]]) for c in kept
                            if _key(c["input"]) != _key(current[owner[c["id"]]])]
                batch = [c for c, _ in filtered]
                owner = [k for _, k in filtered]
            if not batch:
                break
            try:
                found = failing([{"id": i, "input": c} for i, c in enumerate(batch)])
            except SubjectError:
                break  # a subject that crashes on a smaller input: keep what we have
            still_failing = {f["id"] for f in found}
            improved: List[int] = []
            for i, (cand, k) in enumerate(zip(batch, owner)):
                if i in still_failing and k not in improved:
                    current[k] = cand
                    improved.append(k)
            active = improved
            if not active:
                break

        changed = [k for k in range(len(failures)) if _key(current[k]) != _key(failures[k]["input"])]
        if not changed:
            return
        try:
            found = failing([{"id": k, "input": current[k]} for k in changed])
        except SubjectError:
            return
        for f in found:
            shrunk = {key: value for key, value in f.items() if key != "id"}
            failures[f["id"]]["shrunk"] = shrunk
