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
from typing import Any, Dict, List


def _span(root: str, source: Dict[str, Any]) -> List[str]:
    """The traced lines. `path` is relative to `root`, or absolute."""
    path = os.path.join(root, source["path"])
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    start, end = source["lines"]
    if start < 1 or end > len(lines) or start > end:
        raise ValueError(f'{source["path"]}: lines {start}-{end} are outside the file (it has {len(lines)} lines)')
    return lines[start - 1:end]


def _span_hash(root: str, source: Dict[str, Any]) -> str:
    return hashlib.sha256("\n".join(_span(root, source)).encode("utf-8")).hexdigest()


def load(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def pin(path: str, root: str) -> List[Dict[str, Any]]:
    """Fill in every entry's hash; return what was pinned, with each span's first and last line."""
    entries = load(path)
    pinned = []
    for entry in entries:
        span = _span(root, entry["source"])
        entry["source"]["sha256"] = hashlib.sha256("\n".join(span).encode("utf-8")).hexdigest()
        pinned.append({"semantics": entry.get("semantics", ""), "path": entry["source"]["path"],
                       "lines": entry["source"]["lines"], "first": span[0], "last": span[-1]})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return pinned


def check(path: str, root: str) -> List[Dict[str, Any]]:
    """Entries that are not pinned, cannot be read, or whose source text changed."""
    drifted = []
    for entry in load(path):
        source = entry["source"]
        try:
            current = _span_hash(root, source)
        except (OSError, ValueError) as e:
            drifted.append({"semantics": entry["semantics"], "path": source["path"], "reason": str(e)})
            continue
        if "sha256" not in source:
            drifted.append({"semantics": entry["semantics"], "path": source["path"], "reason": "not pinned yet"})
        elif current != source["sha256"]:
            drifted.append({"semantics": entry["semantics"], "path": source["path"],
                            "reason": f'lines {source["lines"][0]}-{source["lines"][1]} changed'})
    return drifted
