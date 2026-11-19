"""Judge mode: the semantic model checks an answer instead of computing one.

Some specifications allow more than one correct answer (pick any free agent,
return the calls in any order), or say what an answer must satisfy rather
than how to compute it. For those, the harness runs the implementation first,
then sends each input together with the implementation's answer to a judge:

    harness -> judge   {"id": 7, "input": {...}, "output": {...}}
                       {"id": 7, "input": {...}, "error": "..."}   (the implementation failed)
    judge -> harness   {"id": 7, "verdict": "accept"}
                       {"id": 7, "verdict": "reject", "reason": "..."}

The judge is a subject like any other: one command, any language.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from .runner import DEFAULT_TIMEOUT, SubjectError, run_subject

VERDICTS = ("accept", "reject")


def requests(cases: Iterable[Dict[str, Any]], impl: Dict[int, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One message per case: the input and what the implementation answered."""
    out = []
    for case in cases:
        answer = impl[case["id"]]
        msg: Dict[str, Any] = {"id": case["id"], "input": case["input"]}
        if "error" in answer:
            msg["error"] = answer["error"]
        else:
            msg["output"] = answer["output"]
        out.append(msg)
    return out


def rejections(command: str, cases: Iterable[Dict[str, Any]], impl: Dict[int, Dict[str, Any]],
               cwd: Optional[str] = None, timeout: float = DEFAULT_TIMEOUT,
               locate: bool = True) -> List[Dict[str, Any]]:
    """Every case whose answer the judge rejects."""
    msgs = requests(cases, impl)
    verdicts = run_subject(command, msgs, cwd=cwd, timeout=timeout, answer_keys=("verdict",), locate=locate)
    rejected = []
    for msg in msgs:
        i = msg["id"]
        verdict = verdicts[i]["verdict"]
        if verdict not in VERDICTS:
            raise SubjectError(f'judge {command!r} gave case {i} the verdict {verdict!r}; '
                               f'expected "accept" or "reject"')
        if verdict == "reject":
            rejected.append({
                "id": i,
                "input": msg["input"],
                "implementation": {"error": True} if "error" in msg else msg["output"],
                "reason": verdicts[i].get("reason", ""),
                **({"implementationError": msg["error"]} if "error" in msg else {}),
            })
    return rejected
