"""Trace: which lines of which source version each semantic model definition stands for.

A trace file is a JSON list of entries:

    {"semantics": "prepare",
     "source": {"path": "src/pipeline.ts", "lines": [120, 164], "sha256": "..."}}

`pin` fills in the hashes from a checkout. `check` reports entries whose source
text has changed since it was pinned, so the semantic model can be re-read against it.
Only file paths, line ranges and text hashes are used, so this works for any
language.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Tuple


def _lines(root: str, source: Dict[str, Any]) -> List[str]:
    """The whole file. `path` is relative to `root`, or absolute."""
    with open(os.path.join(root, source["path"]), encoding="utf-8") as f:
        return f.read().splitlines()


def _span(root: str, source: Dict[str, Any]) -> List[str]:
    """The traced lines."""
    lines = _lines(root, source)
    start, end = source["lines"]
    if start < 1 or end > len(lines) or start > end:
        raise ValueError(f'{source["path"]}: lines {start}-{end} are outside the file (it has {len(lines)} lines)')
    return lines[start - 1:end]


def _hash(lines: List[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _fits(root: str, source: Dict[str, Any]) -> bool:
    try:
        _span(root, source)
        return True
    except ValueError:
        return False


def _span_hash(root: str, source: Dict[str, Any]) -> str:
    return _hash(_span(root, source))


def _moved_to(root: str, source: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """Where the pinned text is now, if it moved unchanged: the window of the
    same length with the pinned hash, nearest to the old lines."""
    try:
        lines = _lines(root, source)
    except OSError:
        return None
    start, end = source["lines"]
    n = end - start + 1
    found = [i for i in range(1, len(lines) - n + 2) if _hash(lines[i - 1:i - 1 + n]) == source["sha256"]]
    if not found:
        return None
    best = min(found, key=lambda i: abs(i - start))
    return best, best + n - 1


def _find_span(root: str, source: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """Where the span's pinned first and last lines are now, for a span whose
    text changed: the first line's text nearest the old start, and the match
    of the last line's text after it nearest the old length. None without both."""
    first, last = source.get("firstLine"), source.get("lastLine")
    if first is None or last is None or not first.strip():
        return None
    try:
        lines = _lines(root, source)
    except OSError:
        return None
    # Indentation counts: it tells a function's closing brace from inner ones.
    starts = [i for i, line in enumerate(lines, 1) if line.rstrip() == first.rstrip()]
    if not starts:
        return None
    old_start, old_end = source["lines"]
    length = old_end - old_start
    for start in sorted(starts, key=lambda i: abs(i - old_start)):
        # Last lines are often just "}": take the match nearest the old length.
        ends = [j for j in range(start, len(lines) + 1) if lines[j - 1].rstrip() == last.rstrip()]
        if ends:
            return start, min(ends, key=lambda j: abs(j - start - length))
    return None


def load(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def pin(path: str, root: str, force: bool = False) -> List[Dict[str, Any]]:
    """Fill in every entry's hash; return what was pinned, with each span's
    first and last line and a status: "new" (not pinned before), "same",
    "moved" (the pinned text now sits at other lines, which are recorded) or
    "changed" (the text differs from what was pinned).

    A changed span means the semantic model may no longer match the code;
    unless `force`, nothing is written when any span changed, so a pin never
    silently claims the model was re-read.
    """
    entries = load(path)
    pinned = []
    for entry in entries:
        source = entry["source"]
        status = "new"
        if "sha256" in source:
            try:
                same = _span_hash(root, source) == source["sha256"]
            except ValueError:
                same = False
            status = "same"
            if not same:
                moved = _moved_to(root, source)
                if moved is not None:
                    status, old = "moved", list(source["lines"])
                    source["lines"] = list(moved)
                else:
                    status = "changed"
                    guess = _find_span(root, source)
        span = _span(root, source) if status != "changed" or _fits(root, source) else []
        if status == "changed" and not span:
            # The lines are past the end of the file now: report it with a
            # suggestion; with --force there is nothing sensible to pin.
            hint = f"; the pinned text is now at lines {guess[0]}-{guess[1]}" if guess else ""
            if force:
                raise ValueError(f'{source["path"]}: lines {source["lines"][0]}-{source["lines"][1]} are outside '
                                 f"the file{hint}; fix the span's lines first")
            info = {"semantics": entry.get("semantics", ""), "path": source["path"], "lines": source["lines"],
                    "first": "(outside the file)", "last": "", "status": status}
            if guess is not None:
                info["suggest"] = list(guess)
            pinned.append(info)
            continue
        info = {"semantics": entry.get("semantics", ""), "path": source["path"], "lines": source["lines"],
                "first": span[0], "last": span[-1], "status": status}
        if status == "moved":
            info["from"] = old
        if status == "changed" and guess is not None and list(guess) != list(source["lines"]):
            info["suggest"] = list(guess)
        pinned.append(info)
        source["sha256"] = _hash(span)
        # The texts of the first and last line, to suggest where a changed span went.
        source["firstLine"], source["lastLine"] = span[0], span[-1]
    if force or not any(p["status"] == "changed" for p in pinned):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return pinned


def check(path: str, root: str) -> List[Dict[str, Any]]:
    """Entries that are not pinned, cannot be read, changed, or moved.

    Each has a `reason`; a span whose text moved unchanged has `moved` set and
    is not a change to re-read the model against.
    """
    drifted = []
    for entry in load(path):
        source = entry["source"]
        name = entry.get("semantics", "")
        if "sha256" not in source:
            drifted.append({"semantics": name, "path": source["path"], "reason": "not pinned yet"})
            continue
        try:
            current = _span_hash(root, source)
        except (OSError, ValueError) as e:
            current = None
            error = str(e)
        if current == source["sha256"]:
            continue
        moved = _moved_to(root, source)
        start, end = source["lines"]
        if moved is not None:
            drifted.append({"semantics": name, "path": source["path"], "moved": True,
                            "reason": f"lines {start}-{end} moved unchanged to {moved[0]}-{moved[1]}"})
        else:
            reason = error if current is None else f"lines {start}-{end} changed"
            guess = _find_span(root, source)
            if guess is not None and list(guess) != [start, end]:
                reason += f"; the pinned text's first and last lines are now at {guess[0]}-{guess[1]}"
            drifted.append({"semantics": name, "path": source["path"], "reason": reason})
    return drifted
