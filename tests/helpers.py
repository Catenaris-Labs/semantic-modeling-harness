"""Shared setup for the tests: paths, the smh runner, configs and fake subjects."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "examples", "gate")
DISPATCH = os.path.join(ROOT, "examples", "dispatch")
APPROVALS = os.path.join(ROOT, "examples", "approvals")
RING = os.path.join(ROOT, "examples", "ringbuffer")
LAKE = shutil.which("lake") or (os.path.expanduser("~/.elan/bin/lake")
                                if os.path.exists(os.path.expanduser("~/.elan/bin/lake")) else None)

# Tests that need node, a C compiler or Lean skip themselves when the tool is
# missing, which is convenient locally but would let CI pass while testing
# less. With SMH_CI=1 every tool is required, except those listed in
# SMH_CI_SKIP (comma-separated, e.g. "lake" for a job without Lean).
# rustup installs into ~/.cargo/bin without touching PATH; put it on PATH for
# the tests and the subjects they start.
_CARGO_BIN = os.path.expanduser("~/.cargo/bin")
if not shutil.which("cargo") and os.path.exists(os.path.join(_CARGO_BIN, "cargo")):
    os.environ["PATH"] = _CARGO_BIN + os.pathsep + os.environ.get("PATH", "")
CARGO = shutil.which("cargo")
_TOOLS = {"node": shutil.which("node"), "cc": shutil.which("cc"), "patch": shutil.which("patch"), "lake": LAKE,
          "cargo": CARGO}
if os.environ.get("SMH_CI") == "1":
    _skip = set(filter(None, os.environ.get("SMH_CI_SKIP", "").split(",")))
    _missing = [t for t, found in _TOOLS.items() if not found and t not in _skip]
    if _missing:
        raise RuntimeError(f"SMH_CI=1 requires {', '.join(_missing)}, which is not installed "
                           "(or list it in SMH_CI_SKIP)")

sys.path.insert(0, ROOT)
import itertools  # noqa: E402

from smh.diff import diff, first_difference  # noqa: E402
from smh.domain import Domain, DomainError  # noqa: E402


def smh(*args, cwd=ROOT):
    env = {**os.environ, "PYTHONPATH": ROOT}
    return subprocess.run([sys.executable, "-m", "smh", *args], cwd=cwd, capture_output=True, text=True, env=env)


def write_config(tmp, config):
    path = os.path.join(tmp, "smh.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f)
    return path


# Each fake implementation reads the gate's cases and misbehaves in one way.
# `answer(c)` is the correct gate answer, so only the misbehavior is checked.
FAKE_PRELUDE = """import json, sys, time
def runs(i):
    d = i["decision"]
    if d == "ask":
        d = "allow" if i["approval"] == "granted" and i["hasAgent"] else "deny"
    return d == "allow" and not any(i["guards"])
def answer(c):
    return {"id": c["id"], "output": {"runs": runs(c["input"])}}
"""

FAKES = {
    "not_an_object": "for l in sys.stdin:\n    c = json.loads(l); print(json.dumps({'id': c['id'], 'output': True}))\n",
    "answers_twice": "for l in sys.stdin:\n    c = json.loads(l); print(json.dumps(answer(c))); print(json.dumps(answer(c)))\n",
    "unknown_id": "for l in sys.stdin:\n    c = json.loads(l); print(json.dumps(answer(c)))\nprint(json.dumps({'id': 999, 'output': {}}))\n",
    "string_id": "for l in sys.stdin:\n    c = json.loads(l); a = answer(c); a['id'] = str(c['id']); print(json.dumps(a))\n",
    # Crashes (like a segfault in C code) on exactly one input.
    "crashes_on_one": ("for l in sys.stdin:\n    c = json.loads(l)\n"
                       "    if c['input'] == {'decision': 'ask', 'approval': 'rejected', 'hasAgent': True, 'guards': [True, False]}:\n"
                       "        sys.stderr.write('Segmentation fault\\n'); sys.exit(139)\n"
                       "    print(json.dumps(answer(c)))\n"),
    # Keeps state across cases: fails once it has seen 40 of them, whatever they are.
    "leaks_state": ("seen = 0\nfor l in sys.stdin:\n    c = json.loads(l); seen += 1\n"
                    "    if seen > 40: sys.exit(1)\n    print(json.dumps(answer(c)), flush=True)\n"),
    # Hangs on one input after answering the cases before it.
    "hangs_on_one": ("for l in sys.stdin:\n    c = json.loads(l)\n"
                     "    if c['id'] == 50: time.sleep(60)\n"
                     "    print(json.dumps(answer(c)), flush=True)\n"),
}


LOOKUP_SEMANTICS = """import json, sys
pre = sys.argv[1:] == ["precondition"]
for line in sys.stdin:
    c = json.loads(line); i = c["input"]
    if pre:
        ok = i["index"] < len(i["items"])
        a = {"id": c["id"], "valid": ok} if ok else {"id": c["id"], "valid": False, "reason": "index out of range"}
    else:
        a = {"id": c["id"], "output": {"item": i["items"][i["index"]]}}   # crashes on an invalid input
    print(json.dumps(a))
"""
