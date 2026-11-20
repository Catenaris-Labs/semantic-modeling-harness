"""Mutation testing: how strong is a check?

A check that passes may mean the code is right, or that the check could not
have noticed it being wrong (a domain too narrow, an output field not in
`observe`, a judge too lenient). To tell these apart, make many small,
mechanical changes to the implementation ("mutants": `<` to `<=`, `and` to
`or`, `true` to `false`, a constant plus one, a negation dropped, a call or
assignment deleted) and run the
check on each. A mutant the check fails on is killed. A mutant it passes
survives, and points at a blind spot, unless the change does not alter
behavior at all (an equivalent mutant).

Mutations are textual, so they work on most C-like and Python-like languages
without parsing them. Comments and string literals are left alone.
"""
from __future__ import annotations

import os
import re
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple


class Mutant(NamedTuple):
    path: str
    line: int          # 1-based
    column: int        # 1-based
    operator: str
    before: str        # the source line as it was
    after: str         # the same line, mutated
    text: str          # the whole mutated file


_LINE_COMMENT = {".py": ("#",), ".rb": ("#",), ".sh": ("#",)}
_C_LIKE_COMMENT = ("//",)


def code_mask(text: str, ext: str) -> List[bool]:
    """For each character: True when it is code, False inside a comment or string."""
    line_comments = _LINE_COMMENT.get(ext, _C_LIKE_COMMENT)
    block = ext not in _LINE_COMMENT       # /* ... */ in C-like languages
    triple = ext == ".py"                  # Python's """...""" and '''...'''
    mask = [True] * len(text)
    i, n = 0, len(text)
    while i < n:
        if any(text.startswith(c, i) for c in line_comments):
            j = text.find("\n", i)
            j = n if j < 0 else j
        elif block and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
        elif triple and text.startswith(('"""', "'''"), i):
            q = text[i:i + 3]
            j = text.find(q, i + 3)
            j = n if j < 0 else j + 3
        elif text[i] in "\"'`":
            q = text[i]
            j = i + 1
            while j < n and text[j] != q and not (text[j] == "\n" and q != "`"):
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
        else:
            i += 1
            continue
        for k in range(i, j):
            mask[k] = False
        i = j
    return mask


def _const(m: "re.Match[str]") -> str:
    return str(int(m.group(0)) + 1)


# (name, pattern, replacement). A replacement is a string or a function of the match.
OPERATORS: List[Tuple[str, str, object]] = [
    ("< to <=", r"(?<![<>=!-])<(?![<=])", "<="),
    ("<= to <", r"(?<![<>=!])<=(?!=)", "<"),
    ("> to >=", r"(?<![<>=!-])>(?![>=])", ">="),
    (">= to >", r"(?<![<>=!])>=(?!=)", ">"),
    ("=== to !==", r"===", "!=="),
    ("!== to ===", r"!==", "==="),
    ("== to !=", r"(?<![=!<>])==(?!=)", "!="),
    ("!= to ==", r"!=(?!=)", "=="),
    ("&& to ||", r"&&", "||"),
    ("|| to &&", r"\|\|", "&&"),
    ("and to or", r"\band\b", "or"),
    ("or to and", r"\bor\b", "and"),
    ("not dropped", r"\bnot\s+", ""),
    ("! dropped", r"!(?!=)", ""),
    ("true to false", r"\btrue\b", "false"),
    ("false to true", r"\bfalse\b", "true"),
    ("True to False", r"\bTrue\b", "False"),
    ("False to True", r"\bFalse\b", "True"),
    ("constant + 1", r"(?<![\w.])\d+(?![\w.])", _const),
    ("+ to -", r"(?<![+e])\+(?![+=])", "-"),
    ("- to +", r"(?<![-e])-(?![-=>])", "+"),
]


_PY_KEYWORDS = {"return", "def", "class", "if", "elif", "else", "for", "while", "try", "except", "finally",
                "with", "import", "from", "raise", "pass", "break", "continue", "global", "nonlocal",
                "yield", "assert", "async", "await", "lambda", "del", "match", "case"}
_C_KEYWORDS = {"return", "if", "else", "for", "while", "do", "switch", "case", "default", "break", "continue",
               "goto", "const", "let", "var", "function", "class", "import", "export", "throw", "try",
               "catch", "finally", "new", "delete", "typeof", "struct", "enum", "static", "int", "long",
               "short", "char", "bool", "float", "double", "unsigned", "signed", "void", "size_t", "auto",
               "yield", "await", "async"}
# A statement worth deleting: a call, an assignment, or an increment, such as
# `store.add(x)`, `total += 1`, `count++;`. Declarations and control flow are
# left alone, since deleting them mostly breaks the build rather than testing
# the check.
_STATEMENT = re.compile(r"^(\s*)([A-Za-z_][\w.\[\]\->]*)\s*(\(.*\)|[-+*/%|&^]?=(?!=).*|\+\+|--)\s*;?\s*$")


def _deletions(path: str, text: str, mask: List[bool], line_starts: List[int]) -> List[Tuple[int, str]]:
    """(line number, replacement line) for each statement that can be deleted."""
    python = os.path.splitext(path)[1].lower() == ".py"
    keywords = _PY_KEYWORDS if python else _C_KEYWORDS
    out = []
    for no, line in enumerate(text.split("\n"), 1):
        start = line_starts[no - 1]
        code = "".join(ch if mask[start + i] else " " for i, ch in enumerate(line)).rstrip()
        m = _STATEMENT.match(code)
        if not m or m.group(2).split(".")[0] in keywords:
            continue
        if not python and not code.endswith(";"):
            continue
        out.append((no, m.group(1) + ("pass" if python else ";")))
    return out


def parse_source(spec: str) -> Tuple[str, Optional[Tuple[int, int]]]:
    """`file` or `file:START-END` (1-based, inclusive)."""
    m = re.fullmatch(r"(.+):(\d+)-(\d+)", spec)
    if m:
        lo, hi = int(m.group(2)), int(m.group(3))
        if lo < 1 or lo > hi:
            raise ValueError(f"bad line range in {spec!r}")
        return m.group(1), (lo, hi)
    return spec, None


def mutants(path: str, text: str, lines: Optional[Tuple[int, int]] = None) -> List[Mutant]:
    """Every single-change mutant of `text`, in source order, without duplicates."""
    ext = os.path.splitext(path)[1].lower()
    mask = code_mask(text, ext)
    line_starts = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]
    source_lines = text.split("\n")
    found: Dict[str, Mutant] = {}
    for name, pattern, repl in OPERATORS:
        for m in re.finditer(pattern, text):
            s, e = m.start(), m.end()
            if not all(mask[s:e]):
                continue
            line = _line_of(line_starts, s)
            if lines and not (lines[0] <= line <= lines[1]):
                continue
            new = repl(m) if callable(repl) else repl  # type: ignore[operator]
            mutated = text[:s] + new + text[e:]
            if mutated == text or mutated in found:
                continue
            col = s - line_starts[line - 1]
            before = source_lines[line - 1]
            after = before[:col] + new + before[col + (e - s):]
            found[mutated] = Mutant(path, line, col + 1, name, before, after, mutated)
    for no, replacement in _deletions(path, text, mask, line_starts):
        if lines and not (lines[0] <= no <= lines[1]):
            continue
        mutated_lines = list(source_lines)
        mutated_lines[no - 1] = replacement
        mutated = "\n".join(mutated_lines)
        if mutated != text and mutated not in found:
            col = len(replacement) - len(replacement.lstrip()) + 1
            found[mutated] = Mutant(path, no, col, "statement deleted", source_lines[no - 1], replacement, mutated)
    return sorted(found.values(), key=lambda mu: (mu.line, mu.column, mu.operator))


def _line_of(line_starts: List[int], pos: int) -> int:
    lo, hi = 0, len(line_starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if line_starts[mid] <= pos:
            lo = mid
        else:
            hi = mid - 1
    return lo + 1


BACKUP_SUFFIX = ".smh-mutate-backup"


class SourceGuard:
    """Writes mutants into a source file in place, and always puts the original back.

    A backup is kept next to the file while mutating; if a run is killed
    hard, the next run finds it and refuses to start until it is restored.
    """

    def __init__(self, path: str):
        self.path = path
        self.backup = path + BACKUP_SUFFIX
        if os.path.exists(self.backup):
            raise ValueError(f"{self.backup} exists: an earlier `smh mutate` run was interrupted. "
                             f"Check that {path} is the original (e.g. `mv {self.backup} {path}`), then rerun.")
        with open(path, encoding="utf-8", newline="") as f:
            self.original = f.read()

    def __enter__(self) -> "SourceGuard":
        with open(self.backup, "w", encoding="utf-8", newline="") as f:
            f.write(self.original)
        return self

    def write(self, text: str) -> None:
        with open(self.path, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def __exit__(self, *exc: object) -> None:
        self.write(self.original)
        os.remove(self.backup)


def run_mutants(sources: List[Tuple[str, Optional[Tuple[int, int]]]],
                outcome: Callable[[], Tuple[str, str]],
                limit: Optional[int] = None,
                progress: Optional[Callable[[int, int], None]] = None) -> List[Dict[str, object]]:
    """Apply each mutant in turn and record what the check made of it.

    `outcome()` runs the check on the files as they are now and returns
    (status, detail): status is "killed" or "survived".
    """
    plan: List[Tuple[SourceGuard, Mutant]] = []
    guards = []
    for path, lines in sources:
        guard = SourceGuard(path)
        guards.append(guard)
        plan.extend((guard, mu) for mu in mutants(path, guard.original, lines))
    if limit is not None:
        plan = plan[:limit]

    results: List[Dict[str, object]] = []
    entered: List[SourceGuard] = []
    try:
        for g in guards:
            g.__enter__()
            entered.append(g)
        for k, (guard, mu) in enumerate(plan):
            if progress:
                progress(k, len(plan))
            guard.write(mu.text)
            try:
                status, detail = outcome()
            finally:
                guard.write(guard.original)
            results.append({"path": mu.path, "line": mu.line, "column": mu.column, "operator": mu.operator,
                            "before": mu.before, "after": mu.after, "status": status, "detail": detail})
    finally:
        for g in entered:
            g.__exit__()
    return results
