"""Run a subject: any command that reads cases on stdin and writes observations on stdout.

Protocol (one JSON object per line, both directions):

    harness -> subject   {"id": 7, "input": {...}}
    subject -> harness   {"id": 7, "output": {...}}

The subject can be written in any language. It may answer in any order, and it
may report {"id": 7, "error": "..."} when the code under test fails.

A judge is run the same way, but it is sent answers to judge and replies with
{"id": 7, "verdict": "accept"} (see judge.py).
"""
from __future__ import annotations

import json
import shlex
import subprocess
from typing import Any, Dict, Iterable, List, Optional, Sequence


class SubjectError(RuntimeError):
    pass


def run_subject(command: str, cases: Iterable[Dict[str, Any]], cwd: Optional[str] = None,
                timeout: float = 600.0,
                answer_keys: Sequence[str] = ("output", "error")) -> Dict[int, Dict[str, Any]]:
    """Feed every case to `command` and return its answers keyed by case id.

    Each answer must carry an "id" and at least one of `answer_keys`.
    """
    case_list: List[Dict[str, Any]] = list(cases)
    payload = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in case_list)
    try:
        proc = subprocess.run(shlex.split(command), input=payload, capture_output=True,
                              text=True, encoding="utf-8", cwd=cwd, timeout=timeout)
    except FileNotFoundError as e:
        raise SubjectError(f"cannot start subject {command!r}: {e}") from e
    except subprocess.TimeoutExpired as e:
        raise SubjectError(f"subject {command!r} did not finish within {timeout:.0f}s") from e
    if proc.returncode != 0:
        raise SubjectError(f"subject {command!r} exited with {proc.returncode}:\n{proc.stderr.strip()}")

    answers: Dict[int, Dict[str, Any]] = {}
    for line_no, line in enumerate(proc.stdout.splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            raise SubjectError(f"subject {command!r} wrote invalid JSON on line {line_no}: {line!r}") from e
        if not isinstance(obj, dict) or "id" not in obj or not any(k in obj for k in answer_keys):
            wanted = " or ".join(f'"{k}"' for k in answer_keys)
            raise SubjectError(f'subject {command!r} line {line_no} needs "id" and {wanted}: {line!r}')
        answers[obj["id"]] = obj

    missing = [c["id"] for c in case_list if c["id"] not in answers]
    if missing:
        raise SubjectError(f"subject {command!r} did not answer {len(missing)} case(s), first ids: {missing[:5]}")
    return answers
