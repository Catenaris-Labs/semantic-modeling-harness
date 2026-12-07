"""Run a subject: any command that reads cases on stdin and writes observations on stdout.

Protocol (one JSON object per line, both directions):

    harness -> subject   {"id": 7, "input": {...}}
    subject -> harness   {"id": 7, "output": {...}}

The subject can be written in any language. It may answer in any order, and it
may report {"id": 7, "error": "..."} when the code under test fails.

A judge is run the same way, but it is sent answers to judge and replies with
{"id": 7, "verdict": "accept"} (see judge.py).

Anything that would let a case go unchecked is an error, never a pass: a
missing, repeated or unknown id, an output that is not an object, a crash or a
timeout. When the subject crashes or hangs, the error names the case.

Large runs are split into contiguous chunks, each sent to its own copy of the
subject at the same time (`set_jobs`). Subjects may therefore run as several
processes at once, and must not share files or other state between runs.
"""
from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

DEFAULT_TIMEOUT = 600.0
# A crash is narrowed down to one case by running halves of the cases again;
# this bounds how many extra runs that may take.
MAX_BISECT_RUNS = 40
# How many copies of a subject may run at once, and the fewest cases worth a
# copy of their own: starting a process costs time, and a subject that keeps
# state between cases should still be caught on a run of this many.
DEFAULT_JOBS = min(os.cpu_count() or 1, 8)
MIN_CHUNK = 250
_jobs = DEFAULT_JOBS


def set_jobs(jobs: int) -> None:
    """Set how many copies of a subject run_subject may start at once."""
    global _jobs
    if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
        raise ValueError(f'"jobs" must be a positive integer, got {jobs!r}')
    _jobs = jobs


def current_jobs() -> int:
    return _jobs


def chunks(case_list: List[Any], jobs: int) -> List[List[Any]]:
    """Split cases into at most `jobs` contiguous chunks of at least MIN_CHUNK cases."""
    n = max(1, min(jobs, len(case_list) // MIN_CHUNK))
    size, extra = divmod(len(case_list), n)
    out, start = [], 0
    for k in range(n):
        end = start + size + (1 if k < extra else 0)
        out.append(case_list[start:end])
        start = end
    return out


class SubjectError(RuntimeError):
    """The check could not be completed.

    `kind` is "start" (the command did not start), "timeout", "crash" (it
    exited non-zero) or "protocol" (it answered wrongly). For a crash
    narrowed down to one case, `case` is that case.
    """

    def __init__(self, message: str, kind: str = "protocol", case: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.kind = kind
        self.case = case


class _Run(NamedTuple):
    returncode: Optional[int]  # None when it timed out
    stdout: str
    stderr: str


def _text(data: Any) -> str:
    if data is None:
        return ""
    return data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data


def _run_once(command: str, cases: List[Dict[str, Any]], cwd: Optional[str], timeout: float,
              env: Optional[Dict[str, str]] = None) -> _Run:
    # ASCII escapes keep every input on one line for any reader: Python's
    # str.splitlines() and Node's readline also end lines at U+2028, U+2029
    # and other characters that may appear raw in JSON strings.
    payload = "".join(json.dumps(c, ensure_ascii=True) + "\n" for c in cases)
    if not command.strip():
        raise SubjectError("cannot start a subject with an empty command", "start")
    try:
        # Its own process group, so a timeout also stops what it started (a
        # launcher such as `cargo run` or `npx` leaves the real program behind).
        proc = subprocess.Popen(shlex.split(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=cwd, env=env, start_new_session=True)
    except OSError as e:
        raise SubjectError(f"cannot start subject {command!r}: {e}", "start") from e
    try:
        out, err = proc.communicate(payload.encode("utf-8"), timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        out, err = proc.communicate()
        return _Run(None, _text(out), _text(err))
    try:
        return _Run(proc.returncode, out.decode("utf-8"), err.decode("utf-8", errors="replace"))
    except UnicodeDecodeError as e:
        # The protocol is UTF-8; anything else is the subject answering wrongly.
        raise SubjectError(f"subject {command!r} wrote output that is not UTF-8 "
                           f"(byte {e.object[e.start:e.start + 1]!r} at position {e.start})", "protocol") from e


def _kill_group(proc: "subprocess.Popen[bytes]") -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()


def _lines(stdout: str) -> List[str]:
    """Answer lines: split at newlines only. str.splitlines() would also split
    at U+2028, U+0085 and others, which JSON allows raw inside strings."""
    lines = stdout.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _answered_ids(stdout: str) -> set:
    """Ids in whatever the subject managed to write, ignoring lines that do not parse."""
    ids = set()
    for line in _lines(stdout):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "id" in obj and not isinstance(obj["id"], (dict, list)):
            ids.add(obj["id"])
    return ids


def _describe(case: Dict[str, Any]) -> str:
    return f'case {case["id"]}: {json.dumps(case["input"], ensure_ascii=False)}'


def _tail(stderr: str, lines: int = 20) -> str:
    kept = stderr.strip().splitlines()[-lines:]
    return "\n".join(kept)


def _locate_crash(command: str, cases: List[Dict[str, Any]], cwd: Optional[str],
                  timeout: float, env: Optional[Dict[str, str]] = None) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Narrow a crash down to one case, by running halves of the cases again."""
    def crashes(sub: List[Dict[str, Any]]) -> bool:
        return _run_once(command, sub, cwd, timeout, env).returncode != 0

    suspects = cases
    runs = 0
    while len(suspects) > 1 and runs < MAX_BISECT_RUNS:
        half = len(suspects) // 2
        first, second = suspects[:half], suspects[half:]
        runs += 1
        if crashes(first):
            suspects = first
            continue
        runs += 1
        if crashes(second):
            suspects = second
            continue
        return ("neither half of these cases crashes it on its own, so the cases affect each other: "
                "does the subject keep state from one case to the next?"), None
    if len(suspects) == 1:
        return f"it crashes on {_describe(suspects[0])}", suspects[0]
    return f"it crashes on one of {len(suspects)} cases, the first being {_describe(suspects[0])}", None


def run_subject(command: str, cases: Iterable[Dict[str, Any]], cwd: Optional[str] = None,
                timeout: float = DEFAULT_TIMEOUT,
                answer_keys: Sequence[str] = ("output", "error"),
                locate: bool = True, jobs: Optional[int] = None,
                env: Optional[Dict[str, str]] = None) -> Dict[int, Dict[str, Any]]:
    """Feed every case to `command` and return its answers keyed by case id.

    Each answer must carry an "id" and at least one of `answer_keys`. With
    `locate`, a crash is narrowed down to the case that causes it (this runs
    the subject again on parts of the cases). Large runs are split into
    chunks run at once (`jobs`, default from set_jobs). `env` replaces the
    subject's environment (coverage sets it).
    """
    case_list: List[Dict[str, Any]] = list(cases)
    parts = chunks(case_list, _jobs if jobs is None else jobs)
    if len(parts) == 1:
        return _run_chunk(command, case_list, cwd, timeout, answer_keys, locate, env)
    with ThreadPoolExecutor(max_workers=len(parts)) as pool:
        futures = [pool.submit(_run_chunk, command, part, cwd, timeout, answer_keys, locate, env) for part in parts]
    answers: Dict[int, Dict[str, Any]] = {}
    for f in futures:              # the first failing chunk in case order is reported
        answers.update(f.result())
    return answers


def _run_chunk(command: str, case_list: List[Dict[str, Any]], cwd: Optional[str], timeout: float,
               answer_keys: Sequence[str], locate: bool,
               env: Optional[Dict[str, str]] = None) -> Dict[int, Dict[str, Any]]:
    run = _run_once(command, case_list, cwd, timeout, env)

    if run.returncode is None:
        answered = _answered_ids(run.stdout)
        pending = [c for c in case_list if c["id"] not in answered]
        msg = f"subject {command!r} did not finish within {timeout:g}s; it answered {len(answered)} of {len(case_list)} cases"
        if pending:
            msg += f"; the first unanswered is {_describe(pending[0])}"
        raise SubjectError(msg, "timeout", pending[0] if pending else None)

    if run.returncode != 0:
        msg = f"subject {command!r} exited with {run.returncode}"
        culprit = None
        if locate and len(case_list) > 1:
            where, culprit = _locate_crash(command, case_list, cwd, timeout, env)
            msg += "; " + where
        elif len(case_list) == 1:
            culprit = case_list[0]
            msg += f" on {_describe(culprit)}"
        if run.stderr.strip():
            msg += ":\n" + _tail(run.stderr)
        raise SubjectError(msg, "crash", culprit)

    expected = {c["id"] for c in case_list}
    answers: Dict[int, Dict[str, Any]] = {}
    for line_no, line in enumerate(_lines(run.stdout), 1):
        if not line.strip():
            continue
        where = f"subject {command!r} line {line_no}"
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            raise SubjectError(f"{where} is not valid JSON: {line!r}") from e
        if not isinstance(obj, dict) or "id" not in obj or not any(k in obj for k in answer_keys):
            wanted = " or ".join(f'"{k}"' for k in answer_keys)
            raise SubjectError(f'{where} needs "id" and {wanted}: {line!r}')
        i = obj["id"]
        if not isinstance(i, int) or isinstance(i, bool) or i not in expected:
            raise SubjectError(f"{where} answers id {json.dumps(i)}, which is not one of the cases sent")
        if i in answers:
            raise SubjectError(f"{where} answers case {i} a second time")
        if "output" in obj and not isinstance(obj["output"], dict):
            raise SubjectError(f'{where}: "output" must be a JSON object, got {json.dumps(obj["output"])}')
        answers[i] = obj

    missing = [c for c in case_list if c["id"] not in answers]
    if missing:
        raise SubjectError(f"subject {command!r} did not answer {len(missing)} case(s); "
                           f"the first is {_describe(missing[0])}")
    return answers
